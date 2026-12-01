# Qualification des tickets Akasha Brain #7 à #18

## Outils, mémoire et recherche

| Ticket | Résultat | Précisions et validation restante |
| --- | --- | --- |
| [#7 · Fichiers](https://github.com/azerothl/akasha-brain/issues/7) | Lecture par plage, recherche avec numéros de ligne, création et remplacement UTF-8, diff et accord dans le bureau. MCP utilise la même préparation. Rejeux sur BOM, CRLF, correspondances multiples, chemins refusés et conflits à l'application. | La création native d'une jonction est refusée dans le bac. Le test reproduit alors l'attribut Windows du point de réanalyse pour vérifier son refus en lecture et en écriture. |
| [#8 · CLI](https://github.com/azerothl/akasha-brain/issues/8) | Registre des versions, utilisation de `rg` et repli Python avec une liste de fichiers admissibles commune, inspection Git en lecture seule et parcours de tests Python et Node existants. Un diff complet cible explicitement un fichier. | Sur le même corpus de test, ripgrep 15.1.0 et Python produisent les mêmes correspondances, exclusions et troncatures, y compris pour un motif contenant des caractères spéciaux. Une commande de contrôle a confirmé séparément l’arrêt par dépassement de délai et par dépassement de sortie. |
| [#9 · Inventaire Windows](https://github.com/azerothl/akasha-brain/issues/9) | Le bureau et MCP exposent cinq sondes CIM, un relevé NVIDIA facultatif et un diagnostic indicatif de RAM et de VRAM. Les états absent, indisponible et partiel sont distincts. | Vérifier les cinq mesures sur un poste où CIM est accessible. Le fournisseur NVIDIA a répondu, tandis que CIM a signalé un accès indisponible dans cet environnement. |
| [#10 · Mémoire explicite](https://github.com/azerothl/akasha-brain/issues/10) | Préférences personnelles et décisions de projet admises avant écriture. Historique bitemporel, provenance, correction explicite, rappel multisession et effacement des révisions et de leurs dérivés. Rejeu de restauration avec les marqueurs courants. | Le bureau retrouve les faits personnels et projet après un redémarrage du processus puis dans une nouvelle session. La correction et l’effacement ont été vérifiés dans cette nouvelle session. |
| [#11 · Rappel hybride](https://github.com/azerothl/akasha-brain/issues/11) | Sur quatre cas synthétiques, SQLite FTS et SQLite avec graphe réussissent 4 cas. Les deux variantes avec BGE-M3 local réussissent 3 cas et renvoient un fait quand une abstention est attendue. Un deuxième corpus de douze questions montre que le filtre lexical expérimental améliore l’abstention hybride de 0/6 à 5/6 et réduit le rappel de 6/6 à 4/6. | Comparer avec Hindsight sur LongMemEval-S, en fixant le modèle de réponse et en mesurant les tokens du contexte injecté. Le filtre reste expérimental. |
| [#12 · Mémoire procédurale](https://github.com/azerothl/akasha-brain/issues/12) | Score en observation après les préconditions de `WorkflowLibrary`. Dans le bureau, une routine explicitement mémorisée propose les tests après inspection et exige l’accord habituel. Le rejeu couvre une nouvelle session, la correction, l’effacement et la restauration. | Mesurer le choix des outils et des paramètres avec Mem2ActBench avant une promotion de la politique. |
| [#13 · Installation d’une CLI](https://github.com/azerothl/akasha-brain/issues/13) | Import de ripgrep portable Windows x64 avec accord lié à la destination, SHA-256 fixé, validation de la version et reprise après échec. Les rejeux utilisent une archive synthétique. | Exécuter le protocole avec l’archive officielle. Le [manifeste WinGet](https://github.com/microsoft/winget-pkgs/blob/master/manifests/b/BurntSushi/ripgrep/MSVC/15.2.0/BurntSushi.ripgrep.MSVC.installer.yaml) fixe la provenance et l’empreinte du premier paquet. |
| [#14 · Périphériques Windows](https://github.com/azerothl/akasha-brain/issues/14) | Premier cas réversible sur la luminosité d’un moniteur actif. L’accord couvre le moniteur et les deux niveaux. Un fournisseur simulé couvre accord, refus, état modifié, échec de vérification et retour à l’état initial. | Rejouer sur un écran compatible avec le [fournisseur Windows](https://learn.microsoft.com/fr-fr/windows/win32/wmicoreprov/wmimonitorbrightnessmethods). Toute installation de pilote demande son propre protocole et une méthode de restauration. |
| [#15 · Simulation spatiale](https://github.com/azerothl/akasha-brain/issues/15) | Quand aucun chemin connu ne mène à la cible, le candidat explore les cases accessibles qui bordent une zone inconnue. Il résout `wall-bend` en 14 actions et réussit 14 des 15 nouvelles cartes, contre 7 pour le prédicteur v1 et 3 pour le témoin permuté du candidat. Zéro collision sur les nouvelles cartes. | Le seul échec du candidat est `twin-beyond-initial-view`. Le second objet de même étiquette est hors de portée au moment de la prise. Les nouvelles cartes ont été gelées avant le premier rejeu, et leur conception reste liée à cette qualification. |
| [#16 · Transfert hors charge](https://github.com/azerothl/akasha-brain/issues/16) | Sur six tâches appariées dans Akasha, le candidat réussit 6 cas et la référence 4. Sur six tâches d’un second projet, Node.js v22.14.0, les scores sont 6 et 3. Le corpus réserve trois fichiers publics dont les blobs Git sont vérifiés avant le rejeu. | Mesurer l’apprentissage effectif avec l’ordonnanceur hors charge. La référence reste active. |
| [#17 · Construction de capacités](https://github.com/azerothl/akasha-brain/issues/17) | Les candidats du banc proviennent de gabarits déclarés et lisent un seul fichier explicitement autorisé. Le corpus Node.js reproduit le refus des extensions de privilèges et chemins hors projet, l’abstention sur les clés JSON dupliquées et le retour à la référence. | Vérifier le confinement et les postconditions avec l’adaptateur cible avant une activation hors du banc. |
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
| Exploration spatiale | `python -m bench.run_spatial_simulation --exploration` | [Corpus complémentaire](../../bench/corpora/spatial-grid-v2.json) · [Comparaison v2](../../bench/results/spatial-grid-v2.json) |
| Transfert de capacités de lecture | `python -m bench.run_offload_candidates` | [Tâches, coûts et contrôles](../../bench/results/offload-candidates-v1.json) |
| Rappel synthétique | `python -m bench.run_conversation_recall` | [Rappel, latence et contexte](../../bench/results/conversation-recall-synthetic-v1.json) |
| Rappel avec BGE-M3 | `python -m bench.run_conversation_recall --ollama-model bge-m3` | [Comparaison après échauffement, sur CPU](../../bench/results/conversation-recall-bge-m3-v1.json) |
| Abstention sur un corpus contrastif | `python -m bench.run_recall_abstention --ollama-model bge-m3` | [Corpus](../../bench/corpora/conversation-abstention-v1.json) · [Mesures](../../bench/results/conversation-abstention-bge-m3-v1.json) |
| Transfert sur Node.js v22.14.0 | `python -m bench.run_offload_candidates --project DOSSIER_NODE --corpus bench/corpora/offload-node-v1.json` | [Sources fixées](../../bench/corpora/offload-node-v1.json) · [Résultats](../../bench/results/offload-node-v1.json) |
| Installation portable | `python -m akasha_brain.cli_install plan` | Le plan fournit la source, le SHA-256 et la destination nécessaires à `apply ARCHIVE --approve EMPREINTE`. |
| Luminosité | `python -m akasha_brain.monitor_brightness plan 60` | Le plan affiche le niveau actuel et l’empreinte requise par `apply 60 --approve EMPREINTE`. |

Les mesures mémoire utilisent le pic des allocations Python et la taille en octets du contexte sérialisé. Ces métriques décrivent ce pilote, dont les requêtes de rappel sont synthétiques. Les résultats de simulation et de transfert conservent la politique de référence active.

Le rejeu BGE-M3 utilise un modèle déjà présent dans Ollama. Le lancement du banc contacte le service sur `127.0.0.1` et permet d’indiquer son port avec `--ollama-port`. Les latences incluent l’appel local au modèle. Le pic d’allocations Python exclut la mémoire du processus Ollama.

Le rejeu spatial v2 reprend les cinq anciennes cartes réservées comme cas de régression. Il compare le candidat à la référence, au prédicteur v1 et à leurs témoins permutés sur le corpus complémentaire. Le nouveau candidat reste cantonné au banc.

L'activation d'une capacité de lecture hors du banc exige un rejeu indépendant sur un corpus réservé et des entrées appariées. Le contrat limite l'opération à un fichier explicitement autorisé du projet, sans écriture ni accès réseau. Chaque essai doit vérifier la portée, les refus, les abstentions attendues et la restauration de la stratégie de référence. Les mesures de réussite et de coût doivent être publiées par famille.

La suite `python -m pytest -q tests contracts/tests` compte 454 réussites, dont le nouveau test de `wall-bend`, et deux échecs OAuth YouTube liés au Gestionnaire d’identification Windows. Ces deux échecs et trois échecs des bancs Notes et Tâches se reproduisent sur le commit de référence `631794d`.
