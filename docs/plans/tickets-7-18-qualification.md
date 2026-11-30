# Qualification des tickets Akasha Brain #7 à #18

## Outils, mémoire et recherche

| Ticket | Résultat | Précisions et validation restante |
| --- | --- | --- |
| [#7 · Fichiers](https://github.com/azerothl/akasha-brain/issues/7) | Lecture par plage, recherche avec numéros de ligne, création et remplacement UTF-8, diff et accord dans le bureau. MCP utilise la même préparation. Rejeux sur BOM, CRLF, correspondances multiples, chemins refusés et conflits à l'application. | La création native d'une jonction est refusée dans le bac. Le test reproduit alors l'attribut Windows du point de réanalyse pour vérifier son refus en lecture et en écriture. |
| [#8 · CLI](https://github.com/azerothl/akasha-brain/issues/8) | Registre des versions, utilisation de `rg` et repli Python avec une liste de fichiers admissibles commune, inspection Git en lecture seule et parcours de tests Python et Node existants. Un diff complet cible explicitement un fichier. | Comparer les deux fournisseurs avec un binaire `rg` réel. Le repli Python et Git ont été rejoués localement. |
| [#9 · Inventaire Windows](https://github.com/azerothl/akasha-brain/issues/9) | Le bureau et MCP exposent cinq sondes CIM, un relevé NVIDIA facultatif et un diagnostic indicatif de RAM et de VRAM. Les états absent, indisponible et partiel sont distincts. | Vérifier les cinq mesures sur un poste où CIM est accessible. Le fournisseur NVIDIA a répondu, tandis que CIM a signalé un accès indisponible dans cet environnement. |
| [#10 · Mémoire explicite](https://github.com/azerothl/akasha-brain/issues/10) | Préférences personnelles et décisions de projet admises avant écriture. Historique bitemporel, provenance, correction explicite, rappel multisession et effacement des révisions et de leurs dérivés. Rejeu de restauration avec les marqueurs courants. | Les écritures du bureau sont des déclarations utilisateur. La provenance identifie leur session. |
| [#11 · Rappel hybride](https://github.com/azerothl/akasha-brain/issues/11) | Banc local sur quatre cas synthétiques avec comparaison Akasha, SQLite FTS et graphe de provenance. Les variantes avec embeddings nécessitent un modèle local. L’index de qualification est reconstruit en mémoire après filtrage. | Rejouer avec un modèle d’embedding local, Hindsight et LongMemEval-S. Fixer le modèle de réponse et mesurer les tokens dans le protocole commun. BEAM reste une comparaison complémentaire. |
| [#12 · Mémoire procédurale](https://github.com/azerothl/akasha-brain/issues/12) | Score en observation après les préconditions de `WorkflowLibrary`. Il combine réussite, échecs et temps mesuré pour les rejeux vérifiés. Un test écarte une compétence interdite et une mesure effacée. | Rejouer la demande de vérifications habituelles après redémarrage et restauration. Mesurer le choix des outils et des paramètres avec Mem2ActBench. |
| [#13 · Installation d’une CLI](https://github.com/azerothl/akasha-brain/issues/13) | Import de ripgrep portable Windows x64 avec accord lié à la destination, SHA-256 fixé, validation de la version et reprise après échec. Les rejeux utilisent une archive synthétique. | Exécuter le protocole avec l’archive officielle. Le [manifeste WinGet](https://github.com/microsoft/winget-pkgs/blob/master/manifests/b/BurntSushi/ripgrep/MSVC/15.2.0/BurntSushi.ripgrep.MSVC.installer.yaml) fixe la provenance et l’empreinte du premier paquet. |
| [#14 · Périphériques Windows](https://github.com/azerothl/akasha-brain/issues/14) | Premier cas réversible sur la luminosité d’un moniteur actif. L’accord couvre le moniteur et les deux niveaux. Un fournisseur simulé couvre accord, refus, état modifié, échec de vérification et retour à l’état initial. | Rejouer sur un écran compatible avec le [fournisseur Windows](https://learn.microsoft.com/fr-fr/windows/win32/wmicoreprov/wmimonitorbrightnessmethods). Toute installation de pilote demande son propre protocole et une méthode de restauration. |
| [#15 · Simulation spatiale](https://github.com/azerothl/akasha-brain/issues/15) | Simulateur CPU déterministe, observation locale versionnée, remise à zéro et vérificateur indépendant. Les dix cartes couvrent navigation, transport, occultation, replanification et ambiguïté. Sur cinq cartes réservées, le prédicteur réussit 4 cas, la référence 2 et le témoin permuté 2. Zéro collision pour les trois. | La carte `wall-bend` reste en échec. Cinq cartes réservées sont insuffisantes pour une décision d’activation. |
| [#16 · Transfert hors charge](https://github.com/azerothl/akasha-brain/issues/16) | Premier rejeu apparié sur six tâches de lecture des fichiers Akasha. Le candidat réussit 6 cas sur 6, la référence 4 sur 6. Le gain vient des deux consultations structurées de JSON. | Mesurer le transfert sur d’autres projets et l’apprentissage effectif avec l’ordonnanceur hors charge. |
| [#17 · Construction de capacités](https://github.com/azerothl/akasha-brain/issues/17) | Les candidats du banc proviennent de gabarits déclarés et lisent un seul fichier explicitement autorisé. Les contrôles vérifient les formats ambigus, l’extension de privilèges, les chemins hors projet et le retour à la référence. | Pour passer hors du banc, figer le contrat du candidat, vérifier le confinement avec l’adaptateur cible et faire rejouer les contrôles par un vérificateur indépendant. |
| [#18 · Coffre et dérivés](https://github.com/azerothl/akasha-brain/issues/18) | Des secrets synthétiques vérifient le refus avant persistance, l’absence de la valeur et de son empreinte dans les traces, les entrées d’embedding et la sauvegarde. Le rejeu vérifie le refus d’accès, l’effacement et la restauration contrôlée. | Rejouer avec le Gestionnaire d’identification Windows sur un poste qui l’expose. Les copies faites par des utilitaires externes ne relèvent pas du registre d’effacement Akasha. |

## Parcours du bureau

- `Lis config.txt de la ligne 10 à 25`
- `Cherche "ancienne_url" dans config.txt et remplace-la par "nouvelle_url"`
- `Crée config.txt avec "mode=local"`
- `Cherche "texte" dans le projet`, `État des CLI`, `Git status`, `Git diff config.txt`
- `Inventaire matériel`
- `Retiens perso éditeur = VS Code`, `Rappelle perso éditeur`, `Corrige projet branche = main`, `Oublie perso éditeur`

## Rejeux

| Rejeu | Commande | Relevé |
| --- | --- | --- |
| Simulation spatiale | `python -m bench.run_spatial_simulation` | [Cartes et mesures](../../bench/results/spatial-grid-v1.json) |
| Transfert de capacités de lecture | `python -m bench.run_offload_candidates` | [Tâches, coûts et contrôles](../../bench/results/offload-candidates-v1.json) |
| Rappel synthétique | `python -m bench.run_conversation_recall` | [Rappel, latence et contexte](../../bench/results/conversation-recall-synthetic-v1.json) |
| Installation portable | `python -m akasha_brain.cli_install plan` | Le plan fournit la source, le SHA-256 et la destination nécessaires à `apply ARCHIVE --approve EMPREINTE`. |
| Luminosité | `python -m akasha_brain.monitor_brightness plan 60` | Le plan affiche le niveau actuel et l’empreinte requise par `apply 60 --approve EMPREINTE`. |

Les mesures mémoire utilisent le pic des allocations Python et la taille en octets du contexte sérialisé. Ces métriques décrivent ce pilote, dont les requêtes de rappel sont synthétiques. Les résultats de simulation et de transfert conservent la politique de référence active.

L'activation d'une capacité de lecture hors du banc exige un rejeu indépendant sur un corpus réservé et des entrées appariées. Le contrat limite l'opération à un fichier explicitement autorisé du projet, sans écriture ni accès réseau. Chaque essai doit vérifier la portée, les refus, les abstentions attendues et la restauration de la stratégie de référence. Les mesures de réussite et de coût doivent être publiées par famille.

La suite `python -m pytest -q tests contracts/tests` compte 453 réussites et deux échecs OAuth YouTube liés au Gestionnaire d'identification Windows. Ces deux échecs et trois échecs des bancs Notes et Tâches se reproduisent sur le commit de référence `631794d`.
