# G13 — YouTube Analytics dans la conversation Windows

Le rejeu a piloté la conversation d’Akasha sur Windows avec une chaîne autorisée dans le navigateur Google et des réponses de l’API YouTube Analytics. Le scénario part d’une session sans projet. Ce relevé publie uniquement la couverture des périodes et les verdicts des contrôles.

| Contrôle | Résultat observé |
| --- | --- |
| Connexion Google en lecture seule | La chaîne a été autorisée dans la session d’origine. |
| Accord avant lecture | L’interface a demandé un accord pour la période choisie. Le refus a déclenché zéro requête. |
| Période complète | 28 jours sur 28. Les vues, le temps de visionnage, les dates couvertes et la source affichés ont été contrôlés à partir de la réponse de l’API. |
| Période partielle | 26 jours sur 28. Le rapport a signalé la couverture partielle et affiché les dates couvertes ainsi que la source. |
| Isolation des sessions | La nouvelle session n’a récupéré ni la connexion ni le rapport. Sa demande de statistiques n’a déclenché aucune requête. |
| Révocation | Google a confirmé le retrait de l’accès. Le jeton a été effacé du Gestionnaire d’identification Windows. |
| Lecture après révocation | L’interface a refusé la lecture et le compteur d’appels réseau est resté inchangé. |

## Suite de tests

Les suites `tests` et `contracts` ont réussi **440 tests** sur Windows. Pytest traitait les avertissements d’exceptions ignorées, notamment lors de la destruction d’objets Tk, comme des erreurs.

```powershell
python -m pytest -q tests contracts --tb=short -W error::pytest.PytestUnraisableExceptionWarning
```

[Mode d’emploi](../../README.md#consulter-les-statistiques-dune-chaîne-youtube) · [Banc de rejeu](../run_g13_youtube.py) · [Tests de la conversation](../../tests/test_desktop_youtube.py)
