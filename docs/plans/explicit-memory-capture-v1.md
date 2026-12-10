# Capture événementielle des faits explicites

Le prototype du ticket #38 s'active en construisant la mémoire avec `ConversationMemory.from_sessions(sessions, capture_events=True)`. L'interface habituelle garde la configuration par défaut. La capture suit les déclarations et corrections explicites déjà admises par la mémoire de conversation.

Les faits et leurs événements sont validés dans la même transaction SQLite. Le journal conserve une séquence croissante, l'identifiant opaque du fait, le type d'événement et une somme de contrôle de ces métadonnées. Le nom, la valeur, le projet et les empreintes des textes utilisateur restent hors du journal. Un appel identique après un redémarrage retrouve le fait existant. Une correction produit son propre événement. L'effacement du fait et de ses dérivés efface leurs événements associés. Les archives contrôlées par Brain gardent leur format et excluent les événements. Après restauration, le journal reprend la séquence locale au prochain enregistrement.

La somme de contrôle détecte une corruption ordinaire. Une personne capable de modifier la base peut la recalculer. La séquence s'applique à une même base physique. Le prototype couvre le rappel des faits explicites dans SQLite et la reprise de son journal local. Une ingestion de texte libre, une consolidation et une comparaison du rappel sémantique nécessitent leurs propres mesures.

## Rejeu Windows

```powershell
python -m pytest -q tests/test_conversation_memory.py
python -m bench.run_memory_capture
```

| Mode | Faits rappelés exactement | Écriture p95 | Rappel p95 | Pic du tas Python | Base de données |
| --- | ---: | ---: | ---: | ---: | ---: |
| Mémoire locale existante | 60/60 | 25,716 ms | 15,879 ms | 63 498 octets | 69 632 octets |
| Capture opt-in | 60/60 | 19,402 ms | 13,796 ms | 49 123 octets | 90 112 octets |

Chaque bras utilise les mêmes 60 entrées synthétiques, sans appel au modèle ni aux embeddings. Les mesures de latence et de tas proviennent d'un passage local avec instrumentation Python. Elles ne suffisent pas à établir un gain de vitesse ou de RAM. Le pic exclut la mémoire native de SQLite et du processus. Le supplément disque mesuré est de 20 480 octets.
