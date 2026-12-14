# Qualification de la délégation en lecture seule

Le prototype #39 utilise le registre des spécialistes existant. Son appelant transmet des extraits déjà autorisés et un contrôle indépendant de la sélection attendue. Le spécialiste Qwen 2.5 0,5B ne reçoit que la question et les extraits. Il rend un identifiant de preuve ou une abstention. L'orchestrateur Qwen 3.5 2B est le repli local dès que la réponse du spécialiste est invérifiable ou indisponible. Le budget définit 8 extraits, 4 096 octets, 48 jetons de sortie par appel et un délai total. Une ambiguïté constatée avant l'appel évite toute génération.

```powershell
python -m pytest -q tests/test_readonly_delegation.py tests/test_specialist_registry.py
python -m bench.run_readonly_delegation --ollama-port 11434
```

Le banc refuse les redirections hors de son point d'entrée local et les réponses incomplètes, ambiguës ou hors budget. Un résultat tardif est écarté ; le délai n'interrompt pas de force un adaptateur bloqué. Le rapport signale les compteurs manquants par `usage_complete: false`, et la commande sort en échec si un verdict est incorrect ou une consommation inconnue, même en cas de repli réussi.

Mesure initiale sur Windows CPU, modèles préchauffés, backend sans cloud et corpus fixe de six cas à partir de textes synthétiques.

| Mode | Verdicts exacts | Latence p95 | Appels | Jetons d'entrée | Jetons de sortie |
| --- | ---: | ---: | ---: | ---: | ---: |
| Orchestrateur seul | 6/6 | 1 893 ms | 5 | 506 | 59 |
| Délégation avec repli | 6/6 | 2 117 ms | 7 | 679 | 58 |

Le petit modèle résout directement trois cas et en renvoie deux vers l'orchestrateur. Les deux modes détectent l'ambiguïté sans génération. Le candidat augmente la latence p95 et les jetons d'entrée sur cet échantillon. Le seuil RAM du registre conditionne le routage. La mesure ne qualifie ni l'empreinte native isolée ni les coûts sur les tâches générales. L'expérimentation est réservée au banc et aux appelants qui fournissent un vérificateur.
