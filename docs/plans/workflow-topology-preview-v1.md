# Topologies paramétrables dans WorkflowLibrary

Le prototype #41 sépare les recettes versionnées des liaisons de nœuds. Le point d'entrée explicite `bind_topology(library, pattern, nodes, allowed=...)` consulte le registre actif de `WorkflowLibrary` sans modifier les sources gelées du banc Notes. Il compile une séquence, une vague parallèle bornée ou une vérification conditionnelle. Chaque rôle est lié à une capacité du registre et à son moteur, son contrat et son budget. Les liaisons sont validées avec les autorisations passées à la bibliothèque. Une vague parallèle refuse les capacités qui écrivent ou produisent des effets. La branche de vérification autorise au plus un second passage de résolution et de vérification. Les liaisons suivent les rôles évalués dans les plans Notes, avec une observation OCR en lecture seule. Des capacités simplement autorisées ne suffisent pas à mélanger tâches et environnements. Seul un rejet explicite, horodaté dans le budget et assorti d'un reçu non vide, autorise la reprise. Un résultat manquant, mal formé ou hors délai bloque la simulation sans nouvel essai et consomme le budget du nœud.

```powershell
python -m pytest -q tests/test_workflow_topology.py tests/test_memory.py tests/test_planning.py
python -m bench.run_workflow_topology
```

| Famille | Nœuds configurés | Compilation médiane | Rejeu médian | Chemin critique simulé | Reçus en série |
| --- | ---: | ---: | ---: | ---: | ---: |
| Routine séquentielle | 3 | 3,499 ms | 0,010 ms | 110 ms | 110 ms |
| Observations indépendantes | 4 | 3,772 ms | 0,012 ms | 120 ms | 140 ms |
| Vérification récupérable | 3 | 3,534 ms | 0,014 ms | 200 ms | 200 ms |

Les valeurs proviennent de dix simulations par famille. Les temps d'exécution estimés utilisent des reçus synthétiques et ne représentent pas des agents ou des outils effectivement exécutés. La compilation et le rejeu sont mesurés séparément du chemin critique. Le coût de conception humaine et une qualification sur des familles réservées avec des capacités réelles restent à mesurer.
