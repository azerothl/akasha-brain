# Rejeu expérimental de recherche par preuves manquantes

Le banc du ticket #40 utilise le rappel G18 existant. Les filtres de portée, de validité, de correction et d'effacement sont appliqués par la mémoire avant l'exploration. La référence et le prototype évaluent les mêmes exigences sur les mêmes résultats initiaux. Le prototype relit au plus douze faits et en cite des extraits dans un contexte de 2 048 octets. Il suit les liens déjà présents entre les faits d'une session quand une preuve manque. Une décision requérant une preuve absente reste en abstention.

```powershell
python -m bench.run_graph_evidence_probe
python -m pytest -q tests/test_graph_evidence_probe.py
```

## Protocole local-evidence-walk.v2

Les deux variantes vérifient le nom exact du fait, ou son nom suivi de sa valeur, après segmentation en mots. Un avis qui cite les mêmes mots dans le désordre ne suffit pas. Le banc refuse les identifiants en double, le mélange de portées et les révisions contradictoires simultanées d'un même nom. Chaque session est explorée au plus une fois. Le plafond de lectures concerne l'examen des preuves après le classement SQLite, pas l'indexation initiale.

Rejeu Windows sur huit scénarios synthétiques, sans requête réseau ni génération. Les deux variantes retrouvent les quatre preuves des cinq cas initiaux et s'abstiennent pour la donnée effacée et celle d'un autre projet. Les trois projets supplémentaires contiennent chacun deux faits liés et trois avis parasites. Le top-3 y trouve seulement la première preuve et s'abstient ; la recherche adaptative trouve les deux en quatre lectures. Au total :

| Mesure | Top-3 | Adaptatif |
| --- | ---: | ---: |
| Verdicts exacts | 5/8 | 8/8 |
| Preuves attendues retrouvées | 7/10 | 10/10 |
| Faits examinés | 19 | 28 |
| Contexte maximal en octets | 294 | 301 |

Le JSON du banc relève la latence locale par scénario ; cet échantillon ne mesure pas un gain de vitesse. Cette comparaison contrôlée ne constitue pas un corpus externe réservé.

Les besoins de preuve sont structurés dans le banc. La sélection des exigences depuis les demandes libres, la comparaison sur corpus multi-hop réservé et les dépendances #11 et #18 restent à qualifier. Le prototype s’exécute uniquement sur demande depuis le banc.
