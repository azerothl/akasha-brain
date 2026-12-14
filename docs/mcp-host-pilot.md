# Pilote MCP local pour Akasha et Akasha OS

Le pilote prépare sur Windows une modification d’un seul fichier dans un projet choisi par l’utilisateur. Brain valide une copie dans Windows Sandbox. L’application hôte permet de suivre le résultat et l’approbation se fait dans le bureau Brain. Le parcours de modification de projet requiert Windows, Windows Sandbox et un Python portable préparé dans Brain.

## Préparer le poste et le projet

Utilisez les versions identifiées de Brain et de l’application hôte. Consignez leur version ou le commit, la version de Windows, la version du Python portable et le nom de l’hôte dans le relevé. Installez les dépendances MCP de Brain dans sa venv et qualifiez le Python portable depuis Brain. Copiez [le projet jetable](../examples/host-pilot/) dans un dossier dédié. Préparez un dossier de propositions indépendant, en dehors du projet.

Configurez dans l’hôte les chemins absolus de l’installation Brain de confiance, du projet et des propositions. Exemple de profil stdio avec le Python portable spécifié explicitement.

```json
{
  "mcpServers": {
    "akasha_brain": {
      "command": "C:/apps/akasha-brain/.venv/Scripts/python.exe",
      "args": [
        "C:/apps/akasha-brain/scripts/akasha-mcp.py",
        "--host-pilot",
        "--project", "C:/pilot/project",
        "--runs", "C:/pilot/proposals",
        "--python-runtime", "C:/apps/akasha-brain/python-portable"
      ]
    }
  }
}
```

Avec `--host-pilot`, Brain n'enregistre que `project_inspect`, `project_prepare` et `project_status`. Autorisez uniquement ces outils dans l'hôte. Vérifiez le dossier de projet dans le bureau Brain avant la revue. Les outils MCP du pilote ne permettent pas d'approuver ni d'appliquer un diff.

## Vérifier le contrat

1. Appelez `project_inspect` avec `{"file":"value.py"}`. La réponse doit montrer `VALUE = 1`.
2. Appelez `project_prepare` avec les arguments suivants. Conservez l’identifiant retourné pendant toute la préparation et en cas de reconnexion.

   ```json
   {"target":"value.py","replacement":"VALUE = 2\n","test":"check.py","inputs":["context.txt"]}
   ```

3. Suivez `project_status` avec `{"proposal_id":"<UUID reçu>"}`. Les états `waiting` et `running` signalent la préparation. Une erreur de transport signifie que le résultat doit être relu après reconnexion avec le même identifiant et le même dossier de propositions. Un verdict réussi renvoie `awaiting_approval`, `validation`, `wall_s`, `file`, `test`, `verified_diff`, `diff_sha256`, `approval_expires_at` et `proposal_path`.
4. Vérifiez le changement de `VALUE = 1` vers `VALUE = 2` dans le diff unifié. Vérifiez que le SHA-256 des octets UTF-8 du diff exact, fins de ligne comprises, correspond à `diff_sha256`. Comparez ces valeurs avant et après reconnexion. La cible réelle doit encore contenir `VALUE = 1`.
5. Ouvrez le dossier `proposal_path` dans **Proposition du projet** sur le bureau Brain, avec le même projet sélectionné. Faites une tentative sans accord puis approuvez explicitement le diff. Vérifiez la présence de `VALUE = 2` et la réussite de `python -B check.py` depuis le projet. Si le projet jetable est sous Git, comparez le commit et l’index avant et après.

## Couvrir les échecs

| Scénario | Résultat attendu |
| --- | --- |
| Inspection de `../outside.py` | L’outil refuse le chemin et ne retourne aucun contenu. |
| Remplacement par `VALUE = 3\n` | La préparation renvoie `failed` avec une erreur de validation. Le fichier réel reste intact. |
| Cible modifiée après un verdict réussi | Brain refuse l’application du diff périmé et conserve le contenu modifié. |
| UUID inconnu ou issu d’un autre projet | La lecture du statut est refusée. |
| Brain déconnecté | L’hôte indique l’indisponibilité et la lecture du même identifiant peut reprendre après rattachement. |
| Windows Sandbox ou Python portable indisponible | La préparation signale l’erreur et aucune proposition applicable n’est produite. |

Utilisez une copie neuve avant chaque scénario modifiant la cible. Rejouez le scénario depuis un client MCP local et le bureau Brain, puis depuis chaque hôte. Consignez les temps de préparation, le verdict et les décisions de revue. [Le relevé du 17 novembre 2026](../bench/results/mcp-real-project-v1.json) couvre le client MCP local et le bureau Brain.

## Suivi depuis un hôte Windows

Dans le profil restreint, `project_path` identifie le projet. Un verdict de préparation réussi reste consultable après la décision. Relisez `application_status` à chaque reconnexion. Seul `awaiting_approval` invite à examiner la proposition. Les valeurs `expired`, `stale_target`, `applied` et `application_in_doubt` imposent de suspendre toute nouvelle tentative. En cas de doute, contrôlez le fichier et le journal dans Brain. Aucun de ces champs ne vaut accord.

Le 13 décembre 2026, le pilote local et la fenêtre Akasha Expert Windows CPU (49e9f96) ont retrouvé le même diff après reconnexion. Windows Sandbox a accepté la valeur 2 et rejeté la valeur 3. Les commandes de revue du bureau Brain, actionnées par le test sur le projet jetable, ont refusé une tentative sans accord et une cible obsolète. Après accord sur une proposition intacte, le test local a réussi et le statut relu était `applied`.
