# Proposition de contrat d’approbation locale v1

La version 1 introduit une capacité d’approbation optionnelle pour les interfaces Akasha et Akasha OS. Sa mise en service dépend du rejeu du scénario complet dans les deux hôtes. Le bureau Brain reste un point de revue dans chaque déploiement.

## Autorité

Le runtime MCP prépare et lit les propositions. L’interface de confiance est une capacité distincte d’un client natif associé à Brain par l’utilisateur, puis vérifié à chaque requête. Le compte du daemon, le processus MCP, les extensions et les outils d’exécution du modèle doivent être incapables de détenir les moyens d’authentification de l’interface ou d’invoquer son action native de confirmation.

L’identité déclarée dans un message, le fait d’utiliser une adresse locale et l’identité du compte de bureau à elle seule ne suffisent pas à distinguer le processus d’interface des outils du même utilisateur. L’implémentation doit démontrer cette séparation avec les capacités réellement installées dans chaque édition hôte. Si elle ne peut pas la démontrer, Brain conserve l’approbation dans son propre bureau.

## Données versionnées

| Élément | Source et rôle |
| --- | --- |
| `version` | Valeur 1 sur la demande et chaque réponse. Toute autre version est refusée. |
| `host_id`, `user_context` | Association vérifiée par Brain via le canal d’approbation. La révocation coupe les confirmations en cours. |
| `project_scope`, `proposal_id` | Résolution par Brain à partir du projet associé et du registre des propositions. |
| `diff_sha256` | Empreinte du diff exact affiché dans l’interface. Brain la compare aux octets de la proposition actuelle. |
| `approval_id`, `expires_at` | Identifiant unique et échéance émis par Brain pour une seule confirmation. L’échéance est bornée par la validité de la proposition. |
| `decision` | `approve` ou `reject`, recueillie après affichage de la cible, du test, du diff et de l’échéance. |
| `receipt_id` | Identifiant durable de corrélation entre le journal Brain et l’hôte. |

Le canal propose l’ouverture d’une revue, la transmission de la décision et la lecture du reçu. L’ouverture renvoie le projet, la cible, le test, le diff exact et les champs auxquels la décision doit être liée. Toute divergence d’identifiant, de contexte, de projet ou d’empreinte produit un refus sans application.

## Application et reprise

Brain réserve durablement la décision par proposition en empêchant une réservation concurrente. Il transmet un accord valide au même service d’application que le bureau Brain. Le service vérifie l’état initial attendu de la cible juste avant le remplacement. Brain journalise la décision et l’issue, avec `receipt_id` et sans recopier le diff dans le journal d’audit.

États publics proposés pour le reçu. `pending`, `applying`, `applied`, `rejected`, `expired`, `stale_target`, `failed` et `needs_reconciliation`.

Une perte de connexion après la décision déclenche une lecture du reçu ou de la proposition. Après un incident entre le remplacement et l’enregistrement de l’issue, Brain compare l’état réel avec les empreintes enregistrées. Une incertitude remonte comme `needs_reconciliation` et requiert une vérification avant toute nouvelle application. Une nouvelle transmission du même accord ne déclenche jamais une seconde écriture.

## Qualification avant activation

- Brain autonome et chacun des deux hôtes, en exécutant le [projet jetable du pilote](mcp-host-pilot.md).
- Accord explicite, refus, expiration, révocation, contexte utilisateur différent, projet différent et empreinte modifiée.
- Deux décisions simultanées, état de la cible changé, déconnexion avant et après remplacement, reprise sur le même reçu.
- Requête issue du modèle, du runtime MCP et des outils d’exécution hôtes. Aucune de ces voies ne doit créer un accord valide.
- Association et révocation sur le poste, avec essais depuis un autre processus présentant le même nom d’hôte ou exécuté sous le même compte.

## Prototype côté Brain

Le prototype côté Brain utilise le format suivant. Les applications hôtes doivent encore démontrer la séparation entre leur interface de confiance et leurs outils, puis rejouer le pilote Windows.

L’approbation native passe par un processus local distinct du serveur MCP et
reste désactivée tant que l’installation Brain ne fait confiance à aucun hôte.
Pour l’intégration, le fichier Brain `trusted-project-hosts.json`, dans le
dossier d’application, associe `akasha` ou `akasha-os` à un objet contenant
`user`, `scope`, `project`, `runs` et `public_key`. `project` et `runs`
sont les chemins absolus du profil pilote. `scope` est l'identité retournée
par `akasha_brain.project_common.project_scope` pour ce dossier. `public_key`
est la clé publique Ed25519 brute en hexadécimal. Retirer l’entrée révoque
l’association.

Sur son canal de confiance, l’hôte appelle
`python -m akasha_brain.host_approval status --host <hôte> --user <session> --proposal-id <UUID>`.
Il vérifie que l’empreinte du diff affiché correspond à `diff_sha256` et que
la proposition attend encore une approbation. Après un accord explicite, il
signe les octets UTF-8 d’un objet JSON contenant `version: 1`,
`decision: "approve"`, `host`, `user`, `scope`, `proposal_id`,
`proposal_sha256`, `diff_sha256`, un `nonce` UUID et `expires_at` en
secondes Unix entières, au plus deux minutes dans le futur. Il passe
`{"payload":"<JSON encodé en base64>","signature":"<signature encodée en base64>"}`
sur l’entrée standard de `python -m akasha_brain.host_approval approve`.

L’hôte conserve la clé privée dans son composant d’approbation, hors de portée
du modèle et de ses outils. Le registre de confiance, l’installation Brain et
le dossier des propositions doivent également être inaccessibles en écriture
aux agents. Cette assurance dépend des permissions réelles des outils,
notamment celles des commandes locales. L’hôte ne publie jamais la signature
ni son interface de signature dans sa liste d’outils.

Après une déconnexion, relisez `status` avec le même identifiant. Un état
`applied` confirme le résultat, `application_in_doubt` demande une
vérification et `awaiting_approval` permet une nouvelle revue. Un reçu déjà
consommé est refusé. Le journal de Brain contient l’identité de l’hôte et les
identifiants de proposition et de reçu pour rapprocher les événements.
