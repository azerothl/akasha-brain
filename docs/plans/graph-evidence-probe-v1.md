# Rejeu expérimental de recherche par preuves manquantes

Le banc du ticket #40 utilise le rappel G18 existant. Les filtres de portée, de validité, de correction et d'effacement sont appliqués par la mémoire avant l'exploration. La référence et le prototype évaluent les mêmes exigences sur les mêmes résultats initiaux. Le prototype relit au plus douze faits et en cite des extraits dans un contexte de 2 048 octets. Il suit les liens déjà présents entre les faits d'une session quand une preuve manque. Une décision requérant une preuve absente reste en abstention.

```powershell
python -m bench.run_graph_evidence_probe
python -m pytest -q tests/test_graph_evidence_probe.py
```

Le rejeu synthétique couvre cinq cas. Les deux variantes obtiennent cinq verdicts exacts et retrouvent les quatre preuves attendues. Pour les deux requêtes sans preuve admissible, le prototype lit six faits par cas contre trois pour la référence. La latence de la recherche dans ces cinq cas est inférieure à 1 ms localement dans les deux bras, après chargement des faits. Les deux bras ont un coût de génération et d'embedding nul. Le test ciblé force une graine sans la totalité des preuves et vérifie que le chemin adaptatif retrouve la preuve liée ou s'abstient si le budget est épuisé.

Les besoins de preuve sont structurés dans le banc. La sélection des exigences depuis les demandes libres, la comparaison sur corpus multi-hop réservé et les dépendances #11 et #18 restent à qualifier. Le prototype s’exécute uniquement sur demande depuis le banc.
