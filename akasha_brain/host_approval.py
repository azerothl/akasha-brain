"""Verify a native host's signed consent outside the model-facing MCP process."""

import argparse
from base64 import b64decode
from datetime import timedelta
import json
from pathlib import Path
import sqlite3
import sys
from uuid import UUID

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from contracts.akasha_contracts.errors import ErrorCode

from .desktop_settings import app_directory
from .experience import transaction
from .project import check_current, apply, expected_files, matches_application, preview_replacement, validated_manifest
from .project_approval import action_key, application_state, require_fresh, utc_now
from .project_audit import record
from .project_common import ProjectError, digest, project_scope, reject


VERSION = 1
MAX_RECEIPT_BYTES = 16_384
HOSTS = {"akasha", "akasha-os"}


def trusted_host(registry: Path, host: str, user: str) -> dict:
    if not isinstance(host, str) or host not in HOSTS:
        reject(ErrorCode.PERMISSION_DENIED, "Application hôte inconnue.")
    try:
        entry = json.loads(registry.read_bytes())[host]
    except (OSError, ValueError, KeyError, TypeError):
        reject(ErrorCode.PERMISSION_DENIED, "Application hôte non associée ou association révoquée.")
    if not isinstance(entry, dict) or not isinstance(user, str) or not user or len(user) > 160 or entry.get("user") != user:
        reject(ErrorCode.PERMISSION_DENIED, "Session hôte non associée.")
    return entry


def load_proposal(binding: dict, proposal_id: str):
    root, runs = Path(binding["project"]), Path(binding["runs"])
    if (not root.is_absolute() or not runs.is_absolute() or not root.is_dir() or not runs.is_dir()
            or root.resolve(strict=True) != root or runs.resolve(strict=True) != runs
            or root.is_relative_to(runs) or runs.is_relative_to(root)):
        reject(ErrorCode.PERMISSION_DENIED, "Dossiers de projet et de propositions non isolés.")
    if project_scope(root) != binding["scope"]:
        reject(ErrorCode.PERMISSION_DENIED, "Le projet associé a changé.")
    folder = runs / "projects" / str(UUID(proposal_id))
    proposal = folder / "proposal"
    paths = (folder / "report.json", proposal / "proposal.json", proposal / "proposal.diff")
    if folder.resolve() != folder or any(path.resolve() != path for path in paths):
        reject(ErrorCode.PERMISSION_DENIED, "Emplacement de proposition invalide.")
    report = json.loads(paths[0].read_bytes())
    if report.get("scope") != binding["scope"] or report.get("status") != "awaiting_approval":
        reject(ErrorCode.PERMISSION_DENIED, "La proposition ne correspond pas à un test réussi pour ce projet.")
    review = preview_replacement(root, proposal)
    encoded = paths[1].read_bytes()
    if digest(encoded) != review.approval_sha256:
        reject(ErrorCode.APPROVAL_REQUIRED, "La proposition a changé pendant sa lecture.")
    manifest = validated_manifest(encoded)
    if (not review.test or review.operation != "replace" or manifest["validation"]["status"] != "passed"
            or manifest["validation"].get("guest_exit_code") != 0x4700
            or manifest["validation"] != report.get("validation")):
        reject(ErrorCode.PERMISSION_DENIED, "Une validation dans le bac est requise.")
    return review, manifest


def proposal_state(review, manifest: dict) -> str:
    state = application_state(review.proposal, action_key(manifest))
    if state is None:
        if review.approval_expires_at <= utc_now():
            return "expired"
        try:
            check_current(review.project, manifest)
        except ProjectError:
            return "stale_target"
        return "awaiting_approval"
    expected, absent = expected_files(manifest)
    return "applied" if matches_application(review.project, expected, absent) else "application_in_doubt"


def consume(registry: Path, envelope: dict) -> dict:
    try:
        payload = b64decode(envelope["payload"], validate=True)
        signature = b64decode(envelope["signature"], validate=True)
        if len(payload) > MAX_RECEIPT_BYTES:
            raise ValueError("receipt length")
        receipt = json.loads(payload)
        host, user = receipt["host"], receipt["user"]
        binding = trusted_host(registry, host, user)
        public = Ed25519PublicKey.from_public_bytes(bytes.fromhex(binding["public_key"]))
        public.verify(signature, payload)
        if type(receipt["version"]) is not int or receipt["version"] != VERSION or receipt["decision"] != "approve":
            raise ValueError("receipt version or decision")
        if receipt["scope"] != binding["scope"] or type(receipt["expires_at"]) is not int:
            raise ValueError("receipt scope or expiry")
        nonce = str(UUID(receipt["nonce"]))
        proposal_id = str(UUID(receipt["proposal_id"]))
    except (InvalidSignature, ValueError, KeyError, TypeError, AttributeError):
        reject(ErrorCode.APPROVAL_REQUIRED, "Reçu d’approbation hôte invalide.")
    now = utc_now()
    if not now.timestamp() < receipt["expires_at"] <= (now + timedelta(minutes=2)).timestamp():
        reject(ErrorCode.APPROVAL_EXPIRED, "Le reçu d’approbation est expiré ou son échéance est invalide.")

    review, manifest = load_proposal(binding, proposal_id)
    if receipt["proposal_sha256"] != review.approval_sha256 or receipt["diff_sha256"] != digest(
        review.diff.encode("utf-8")
    ):
        reject(ErrorCode.APPROVAL_REQUIRED, "Le diff ou la version de la proposition a changé.")
    require_fresh(review.approval_expires_at)
    # A durable nonce precedes the guarded write. If the process is interrupted,
    # status inspection is the only replay path for the same receipt.
    def require_consent():
        if binding != trusted_host(registry, host, user):
            reject(ErrorCode.PERMISSION_DENIED, "L’association hôte a changé.")
        if receipt["expires_at"] <= utc_now().timestamp():
            reject(ErrorCode.APPROVAL_EXPIRED, "Le reçu d’approbation est expiré.")

    if receipt["expires_at"] > review.approval_expires_at.timestamp():
        reject(ErrorCode.APPROVAL_EXPIRED, "Le reçu dépasse la validité de la proposition.")
    with transaction(registry.with_name("host-approvals.sqlite")) as db:
        db.execute("BEGIN IMMEDIATE")
        require_consent()
        db.execute("""CREATE TABLE IF NOT EXISTS receipts (
            host TEXT, nonce TEXT, proposal_id TEXT, received_at TEXT, PRIMARY KEY (host, nonce)
        )""")
        try:
            db.execute("INSERT INTO receipts VALUES (?, ?, ?, ?)",
                       (host, nonce, proposal_id, utc_now().isoformat()))
        except sqlite3.IntegrityError:
            reject(ErrorCode.APPROVAL_REQUIRED, "Ce reçu d’approbation a déjà été utilisé.")
    if proposal_state(review, manifest) != "awaiting_approval":
        reject(ErrorCode.CONTRACT_PRECONDITION_FAILED, "Consultez l’état de l’application précédente.")
    reason = f"{host}:{proposal_id}:{nonce}"
    record(review.proposal, action="host_approval", risk="R2", actor=host, decision="accepted", reason=reason)
    result = apply(review.project, review.proposal, review.approval_sha256, before_effect=require_consent)
    if result.get("replayed"):
        reject(ErrorCode.CONTRACT_PRECONDITION_FAILED, "Une approbation concurrente a appliqué le diff.")
    return {**result, "proposal_id": proposal_id, "receipt_id": nonce}


def status(registry: Path, host: str, user: str, proposal_id: str) -> dict:
    proposal_id = str(UUID(proposal_id))
    binding = trusted_host(registry, host, user)
    review, manifest = load_proposal(binding, proposal_id)
    return {
        "status": proposal_state(review, manifest),
        "proposal_id": proposal_id,
        "project_scope": binding["scope"],
        "file": review.target,
        "proposal_sha256": review.approval_sha256,
        "diff_sha256": digest(review.diff.encode("utf-8")),
        "approval_expires_at": review.approval_expires_at.isoformat(),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    commands.add_parser("approve")
    inspect = commands.add_parser("status")
    inspect.add_argument("--host", choices=sorted(HOSTS), required=True)
    inspect.add_argument("--user", required=True)
    inspect.add_argument("--proposal-id", required=True)
    args = parser.parse_args()
    registry = app_directory() / "trusted-project-hosts.json"
    try:
        if args.action == "approve":
            request = sys.stdin.buffer.read(MAX_RECEIPT_BYTES + 1)
            if len(request) > MAX_RECEIPT_BYTES:
                raise ValueError("Reçu trop volumineux.")
            result = consume(registry, json.loads(request))
        else:
            result = status(registry, args.host, args.user, args.proposal_id)
    except ProjectError as error:
        result = {"status": "refused", "error": {"code": error.error.code.value, "message": str(error)}}
    except (OSError, ValueError, TypeError, KeyError, sqlite3.Error):
        result = {"status": "unavailable", "error": {"message": "Le reçu ou la proposition ne peut pas être vérifié."}}
    print(json.dumps(result, ensure_ascii=True))


if __name__ == "__main__":
    main()
