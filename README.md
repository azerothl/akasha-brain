# Akasha Brain

MVP Windows d’un système agentique composé de modèles, d’outils et de compétences spécialisés. Le banc local permet de suivre le graphe d’une tâche, de vérifier une réparation et d’exercer l’évolution bornée. Les phases 0 à 6 sont qualifiées sur le banc bureau et code. [Audit de validation](docs/plans/phase6_status.md#audit-des-preuves-des-phases-0-à-6)

La conversation Windows permet aussi d’examiner un projet, de comparer des documents et de reprendre certaines demandes après qualification d’une capacité locale. La génération d’images sur CPU dispose de parcours CLI et MCP sans fenêtre sur Windows et Linux. Le parcours Linux a été validé sous Ubuntu WSL2 avec Bubblewrap. [État livré et preuves](docs/plans/phase6_status.md#interfaces-et-capacités-livrées-après-la-qualification-du-banc)

## Installer le MVP sur Windows

Utilisez Windows 11 x64 24H2 ou plus récent, sur une édition compatible avec Windows Sandbox et avec la virtualisation activée. Activez la fonctionnalité Windows Sandbox dans les fonctionnalités Windows ou avec `Enable-WindowsOptionalFeature -Online -FeatureName Containers-DisposableClientVM -All` dans un PowerShell administrateur. Redémarrez si Windows le demande. [Installation de Windows Sandbox](https://learn.microsoft.com/en-us/windows/security/application-security/application-isolation/windows-sandbox/windows-sandbox-install)

Ouvrez Windows Sandbox une première fois pour recevoir la mise à jour avec la CLI, puis vérifiez que `wsb.exe list --raw` fonctionne dans votre session Windows. [Version avec la CLI](https://learn.microsoft.com/en-us/windows/security/application-security/application-isolation/windows-sandbox/windows-sandbox-versions)

Installez Conda pour obtenir le Python 3.12.7 x64 du banc avec Tcl/Tk. Installez Git for Windows et rendez `git` disponible dans PowerShell. Le protocole RapidOCR vérifie le binaire de Git `2.49.0.windows.1`. [Installation de Conda sous Windows](https://docs.conda.io/projects/conda/en/stable/user-guide/install/windows.html) · [Version de Git qualifiée](https://github.com/git-for-windows/git/releases/tag/v2.49.0.windows.1)

Pour initialiser un nouveau PowerShell, lancez `conda init powershell` depuis l’invite Miniconda puis rouvrez PowerShell. Clonez `main` et préparez l’environnement hôte. [Initialisation de Conda](https://docs.conda.io/projects/conda/en/stable/commands/init.html)

```powershell
git clone --branch main https://github.com/azerothl/akasha-brain.git
Set-Location akasha-brain

conda create --name akasha-brain-win --override-channels -c defaults `
    'python=3.12.7=h14ffc60_0' 'sqlite=3.45.3=h2bbff1b_0' 'tk=8.6.14=h0416ee5_0' `
    'libffi=3.4.4=hd77b12b_1' 'zlib=1.2.13=h8cc25b3_1' 'vc=14.40=h2eaa2aa_1' `
    'vs2015_runtime=14.40.33807=h98bb1dd_1'
conda activate akasha-brain-win
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install 'jsonschema==4.26.0' 'pytest==9.2.0' 'Pygments==2.21.0' 'pillow==13.0.0' 'cryptography==50.0.2'
.\.venv\Scripts\python.exe -m pip check
```

`cryptography` génère les certificats TLS temporaires des tests et du banc G11.

Préparez le Python portable que le lanceur copiera dans Windows Sandbox. Le bac reçoit la bibliothèque standard et Tcl/Tk. Le lanceur y configure les chemins Tcl/Tk et ajoute les dépendances nécessaires au scénario.

```powershell
$ErrorActionPreference = 'Stop'
$pythonHome = $env:CONDA_PREFIX
$pythonPortable = Join-Path $env:LOCALAPPDATA 'AkashaBrain\python-portable-3.12.7'
$lib = Join-Path $pythonPortable 'Lib'
New-Item -ItemType Directory -Path $lib -Force | Out-Null

$runtimeFiles = 'python.exe', 'pythonw.exe', 'python3.dll', 'python312.dll', 'LICENSE_PYTHON.txt'
foreach ($file in $runtimeFiles) {
    Copy-Item -LiteralPath (Join-Path $pythonHome $file) -Destination $pythonPortable
}
$nativeFiles = 'sqlite3.dll', 'tcl86t.dll', 'tk86t.dll', 'ffi.dll', 'zlib.dll', `
    'msvcp140.dll', 'vcruntime140.dll', 'vcruntime140_1.dll'
foreach ($file in $nativeFiles) {
    Copy-Item -LiteralPath (Join-Path $pythonHome "Library\bin\$file") -Destination $pythonPortable
}
Copy-Item -LiteralPath (Join-Path $pythonHome 'DLLs') -Destination $pythonPortable -Recurse
foreach ($folder in 'tcl8.6', 'tk8.6') {
    Copy-Item -LiteralPath (Join-Path $pythonHome "Library\lib\$folder") -Destination $pythonPortable -Recurse
}
Get-ChildItem -LiteralPath (Join-Path $pythonHome 'Lib') |
    Where-Object { $_.Name -notin @('site-packages', '__pycache__') } |
    ForEach-Object { Copy-Item -LiteralPath $_.FullName -Destination $lib -Recurse }

& (Join-Path $pythonPortable 'python.exe') -c 'import sqlite3, tkinter; print(sqlite3.sqlite_version, tkinter.TkVersion)'
```

## Ouvrir Akasha Brain depuis Windows

Depuis la racine du dépôt, créez une fois le raccourci et enregistrez le chemin du Python portable.

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File .\scripts\install-windows.ps1 -PythonRuntime $pythonPortable
```

Ouvrez **Akasha Brain** dans le menu Démarrer. Dans **Conversation**, indiquez le dossier à vérifier ou sélectionnez-le. Akasha examine les manifestes Python et npm, contrôle la syntaxe Python et affiche les tests repérés. Pour `check.py`, `verify.py`, `unittest` ou un projet JavaScript qui déclare `node --test` et dont les tests sont repérés, **Lancer les tests dans le bac** exécute les tests sur une copie isolée, hors ligne, et affiche le verdict. Le parcours JavaScript utilise `node.exe` depuis le `PATH` Windows.

**Nouvelle session** ouvre une conversation isolée. Le sélecteur **Session** permet de rouvrir une conversation avec le projet choisi, le niveau de résumé et les derniers tests repérés dans cette session. Le registre `conversation-sessions.sqlite` dans le dossier `--runs` conserve ces faits selon leur échéance. Les messages libres restent en mémoire pendant l’exécution. [Rejeu Windows G1](bench/results/conversation-sessions-g1-v1.json)

Pour aligner deux PNG du projet, écrivez « Oriente source.png comme repère.png ». La référence doit montrer le même motif à l’orientation souhaitée. Akasha affiche le PNG et l’angle quand une seule rotation convient. Si plusieurs rotations donnent la même image, il signale l’ambiguïté. Ajoutez « selon les coins uniquement » pour limiter les indices autorisés. Le bouton **Enregistrer l’image…** permet de conserver le résultat. [Rejeu des rotations](bench/results/planner-rotation-ambiguity-v1.json)

Ajoutez `--idle-simulations` à la commande de lancement du bureau pour comparer deux politiques Notes sur des cas synthétiques pendant l’inactivité. Le bureau journalise les essais dans `idle-simulations/` sous `--runs`. Une tâche interactive reprend la main au prochain point sûr et le graphe actif reste en place. Dans le rejeu G4, les deux exécutions Notes ont passé les 4 tests et le contrôle SQLite, et le délai de préemption ajouté au p95 était de 1,416 ms pour un plafond de 3 s. [Rejeu Windows G4](bench/results/idle-simulation-g4-v1.json)

Pour sceller une clé dans le Gestionnaire d’identification Windows, saisissez `Clé API :` suivi de sa valeur dans la conversation. Les formats de jeton reconnus peuvent aussi être collés seuls. La conversation affiche l’identifiant de référence. **Secrets…** permet de vérifier la disponibilité d’une clé après autorisation, ou de l’effacer. Le fichier `conversation-vault.sqlite` conserve la référence, sa session et son échéance. Le rejeu G2 a vérifié la résolution après redémarrage, les refus entre sessions, la sauvegarde et l’effacement natif. [Rejeu Windows G2](bench/results/conversation-vault-g2-v1.json)

Activez les demandes libres avec `-Communication @($moteur, $ggufCommunication, $tokenizer)` lors de la création du raccourci. Utilisez le GGUF Qwen3.5-2B Q8_0 qualifié et le moteur et le tokenizer épinglés du [banc de communication](bench/measurements_phase0.md#provenance-et-licences). Le démarrage direct accepte les mêmes chemins après `--communication`. Le modèle local propose un plan pour les résultats demandés. Vous pouvez demander de vérifier et de résumer un même dépôt en une phrase. L’examen statique indique quels tests peuvent être lancés et le résumé s’appuie sur la documentation et les manifestes du dépôt. Akasha peut aussi comparer deux documents texte ou Markdown du dossier choisi. Indiquez leurs chemins et mettez entre guillemets ceux qui contiennent des espaces. Lorsqu’un outil manque, la conversation le signale. L’exécution dans le bac et l’application d’un diff conservent leurs accords respectifs.

Après un résumé, écrivez « Fais-moi un résumé plus complet » pour approfondir le même projet. La vue détaillée consulte la documentation et les manifestes. Elle lit aussi une sélection des sources JavaScript ou TypeScript pour relier les écrans, les routes et leurs appels aux fichiers et lignes concernés. Cette analyse statique se fait en lecture seule.

Une capacité manquante déclenche une recherche locale et un relevé technique dans `runs/capability-recovery.sqlite`. Pour essayer la reprise automatique, choisissez un dossier contenant un PNG ou JPEG et écrivez « Lis le texte de capture.png ». Si les artefacts RapidOCR sont installés, Akasha valide l’adaptateur sur deux images synthétiques dans Windows Sandbox, puis reprend la demande dans un autre bac. Le texte restitué est limité à 96 octets par lecture. Akasha réutilise la qualification tant que les artefacts correspondent, et retire l’activation si le contrôle échoue à l’usage. Le registre conserve les décisions techniques et la preuve de qualification.

G3 distingue les demandes à clarifier, les accords en attente, les refus, les capacités manquantes et l’abstention après un contrôle en échec. Après rejeu synthétique, Akasha peut reprendre une comparaison explicite par un chemin local, corriger un écart d’encodage UTF-16 avec marque d’encodage ou préparer une compétence candidate qui lit un document puis compare deux versions. L’adaptateur RapidOCR est évalué dans Windows Sandbox. Une lacune récurrente de transcription WAV et FLAC peut produire un dossier d’évaluation de spécialiste après accord. Chaque téléchargement exige son propre accord. [Validation G3](bench/results/gap-resolution-g3-v1.json)

Depuis l’interface Windows, la qualification RapidOCR sur CPU et la première lecture ont pris **121,125 s**. Après redémarrage, Akasha a réutilisé la qualification et lu une deuxième image en **67,484 s**. Les entrées sont restées intactes et les 256 tests automatisés ont réussi. [Relevé de validation](bench/results/conversation-capability-recovery-v1.json)

Pour générer une image, écrivez « Génère une image d’un chat faisant un selfie devant un miroir ». Akasha cherche l’archive CPU et les poids épinglés dans son cache et dans le dossier Téléchargements. Il affiche la source, la licence, la taille et l’empreinte de chaque fichier manquant. **Autoriser ce téléchargement** vaut pour le fichier affiché. Une fois les deux SHA-256 vérifiés, Akasha qualifie SD-Turbo sur une image synthétique, puis reprend votre demande dans un bac neuf de 8 Gio, hors ligne. Sous Windows, le bac démarre sans fenêtre. Akasha reçoit le PNG 512 × 512 par la sortie standard de l’invité via `hcsdiag.exe`, vérifie sa taille et son empreinte avant décodage, puis affiche le résultat dans la conversation. La CLI image peut enregistrer le résultat avec `--output`. Si le modèle de communication local est configuré, Akasha l’utilise pour traduire la description en anglais. [Moteur CPU](https://github.com/leejet/stable-diffusion.cpp/releases/tag/master-955-b7a74e6) · [Poids et licence](https://huggingface.co/samoudi/sd-turbo-gguf)

Sur Documentalist (`4538575`), le résumé détaillé a lu 49 sources JavaScript et TypeScript. La relance a pris **0,328 s** et produit 12 références vérifiées, dont le filtrage de la recherche, l’instantané de publication et l’écriture chiffrée dans SQLite. Les 163 empreintes comparées et l’état Git sont identiques avant et après l’essai en lecture seule. [Relevé de validation](bench/results/documentalist-code-summary-v1.json)

Pour lire un fichier, écrivez `Lis value.py`. Pour tester un remplacement, saisissez `Remplace "VALUE = 7" par "VALUE = 11" dans value.py`, indiquez le chemin relatif d’un script de test existant, puis confirmez **Tester le remplacement**. Le verdict et l’aperçu du diff reviennent dans la conversation. **Examiner le diff** ouvre la fenêtre d’approbation avec le diff complet.

Pour exécuter la démonstration, écrivez « Lance le banc Notes » et confirmez. L’onglet **Exécutions** affiche le graphe, le détail des étapes et l’historique du banc Notes. **Préparer un projet** reste accessible pour un fichier de remplacement complet ou une opération sur les chemins.

Terminez la session Windows Sandbox éventuellement ouverte avant de lancer une tâche. La référence fixe doit afficher **Réussi · 3/3 étapes**, avec les quatre tests et le contrôle SQLite. L’historique du desktop est enregistré sous `%LOCALAPPDATA%\AkashaBrain\runs` par défaut.

Le desktop est aussi accessible depuis PowerShell. Passez `--runs` pour choisir le dossier de l’historique.

```powershell
.\.venv\Scripts\python.exe -m akasha_brain.desktop --python-runtime $pythonPortable
```

### Générer le diff sur CPU et vérifier le bureau avec RapidOCR

Installez les versions OCR du manifeste. Récupérez le GGUF et le tokenizer aux révisions indiquées dans les mesures de phase 0, ainsi que le `rbitnet-server.exe` Windows du banc. Le lanceur vérifie les trois SHA-256. Le binaire accepté provient du build local documenté en phase 0 et doit être fourni avec le jeu d’artefacts qualifié. [Provenance des modèles et de Rbitnet](bench/measurements_phase0.md#provenance-et-licences) · [Empreintes attendues](docs/plans/phase0_status.md#inférence-cpu-et-réparation-des-notes)

```powershell
$ocr = (Get-Content -LiteralPath 'akasha_brain/protocols/notes-desktop-ocr-v2.json' -Raw | ConvertFrom-Json).ocr.packages
$ocrPackages = @($ocr.PSObject.Properties | ForEach-Object { '{0}=={1}' -f $_.Name,$_.Value })
.\.venv\Scripts\python.exe -m pip install @ocrPackages
.\.venv\Scripts\python.exe -m pip check

$moteur = 'C:\chemin\vers\rbitnet-server.exe'
$gguf = 'C:\chemin\vers\Qwen3-8B-Q4_K_M.gguf'
$tokenizer = 'C:\chemin\vers\tokenizer.json'
.\.venv\Scripts\python.exe -m akasha_brain.desktop --python-runtime $pythonPortable `
    --rbitnet $moteur $gguf $tokenizer --rapidocr
```

Pour retrouver ce parcours dans le menu Démarrer, recréez le raccourci avec `& .\scripts\install-windows.ps1 -Rbitnet @($moteur, $gguf, $tokenizer)`.

Le parcours complet doit afficher **Réussi · 4/4 étapes**. Le graphe présente le premier diff vérifié, les quatre tests et SQLite. La dernière étape relance l’application Notes dans le même bac puis vérifie la note avec RapidOCR et SQLite. Si le lanceur signale des entrées différentes du protocole bureau figé, comparez Git, Python portable, les modèles ONNX et les DLL Visual C++ de `System32` au [manifeste RapidOCR v2](akasha_brain/protocols/notes-desktop-ocr-v2.json). Le [profil matériel qualifié](docs/plans/phase1_status.md#configuration-qualifiée) indique les ressources observées.

En ligne de commande, vous pouvez inspecter le plan Notes puis exécuter la référence fixe. Le rapport `report.json` est conservé dans le nouveau dossier de sortie.

```powershell
.\.venv\Scripts\python.exe -m akasha_brain compile contracts/examples/goal_notes_regression.json
$rapport = Join-Path $env:LOCALAPPDATA "AkashaBrain\notes-$([guid]::NewGuid().ToString('N'))"
.\.venv\Scripts\python.exe -m akasha_brain run contracts/examples/goal_notes_regression.json `
    --python-runtime $pythonPortable --output $rapport
```

## Générer une image sans fenêtre en CLI

Depuis la racine du dépôt sous Windows, utilisez la venv et le Python portable préparés ci-dessus. Le parcours image utilise `wsb.exe` et `hcsdiag.exe`. Terminez toute session Windows Sandbox active avant le lancement.

```powershell
.\.venv\Scripts\python.exe -m akasha_brain.image_cli --python-runtime $pythonPortable `
    --prompt "A cat taking a mirror selfie with a smartphone visible in its paw" `
    --output .\selfie.png
```

Sous Linux, utilisez un hôte x86_64 compatible avec le binaire Ubuntu 24.04 du catalogue, un compte non privilégié, Python 3 système à `/usr/bin/python3` et Bubblewrap avec les espaces de noms utilisateur activés. Depuis le checkout, préparez une venv avec Python 3.12 et installez les dépendances hôtes.

```bash
python3.12 -m venv .venv
./.venv/bin/python -m pip install 'jsonschema==4.26.0' 'Pygments==2.21.0' 'Pillow==13.0.0'
./.venv/bin/python -m akasha_brain.image_cli \
  --prompt "A cat taking a mirror selfie with a smartphone visible in its paw" \
  --output selfie.png
```

La CLI indique la taille, la source, la licence et l’empreinte de chaque artefact manquant et attend un accord distinct dans le terminal. Les poids déjà présents et vérifiés sont réutilisés. `--runs` permet de choisir le dossier du registre et du cache `image-engine`. Le backend Linux vérifie le confinement avant de démarrer le moteur, avec les entrées en lecture seule et un espace temporaire privé. Le PNG sort par un flux borné. Akasha le vérifie, retire ses métadonnées et renvoie sa taille et son SHA-256 dans le relevé JSON. Le fichier de destination doit être nouveau.

Le dossier par défaut est `%LOCALAPPDATA%\AkashaBrain\runs` sous Windows et `~/AkashaBrain/runs` sous Linux lorsque `LOCALAPPDATA` est absent. Le cache contient l’archive CPU propre à la plateforme et les mêmes poids SD-Turbo Q4_0. La CLI et MCP transmettent la description fournie au moteur. La conversation Windows peut la traduire en anglais avec son modèle de communication configuré.

Le rejeu du selfie a pris **85 s** depuis la conversation Windows avec la qualification en cache, avant l’extraction du backend commun. Sous Ubuntu WSL2, la CLI a refusé le téléchargement sans accord, vérifié l’archive Linux après accord, qualifié le moteur et exporté le PNG en **66,6 s** au total. Le fichier a conservé la même empreinte après copie. La suite Windows a passé 260 tests et les contrôles ciblés Linux en ont passé 7. [Relevé Windows et Linux](bench/results/image-windows-linux-v1.json)

Avec l’export Windows sans fenêtre, la CLI a qualifié le moteur et exporté le selfie en **103,6 s**. La conversation a réutilisé la qualification et affiché le même PNG 512 × 512 en **52,9 s**, avec le même SHA-256. Les deux rejeux ont utilisé la sortie standard HCS, avec le réseau désactivé et les entrées en lecture seule. [Relevé Windows headless](bench/results/image-windows-headless-v1.json)

## Utiliser Akasha Brain depuis un agent

Installez le SDK MCP dans la venv du projet, puis déclarez le serveur dans votre client MCP local. Le serveur utilise les entrées et sorties standard du processus. [Configuration d’un client MCP](https://py.sdk.modelcontextprotocol.io/get-started/real-host/)

```powershell
.\.venv\Scripts\python.exe -m pip install 'mcp==2.0.1'
```

Adaptez les chemins absolus de cet exemple au dépôt.

```json
{
  "mcpServers": {
    "akasha-brain": {
      "command": "D:/dev/akasha-brain/.venv/Scripts/python.exe",
      "args": ["D:/dev/akasha-brain/scripts/akasha-mcp.py"]
    }
  }
}
```

L’agent peut appeler `notes_plan`, puis `notes_start` pour obtenir un identifiant et `notes_status` pour suivre la tâche jusqu’au verdict. Le résultat indique les tests, SQLite et, si le parcours le produit, le diff vérifié. Ces appels opèrent sur le banc synthétique Notes dans Windows Sandbox.

Le serveur relit le dossier Python portable enregistré par l’application. Les arguments `--python-runtime`, `--rbitnet` et `--rapidocr` permettent de configurer son lancement. `--runs` choisit le dossier des rapports Notes et des propositions de projet, par défaut `%LOCALAPPDATA%\AkashaBrain\agent-runs` sous Windows. `--image-runs` choisit séparément le registre de qualification et le cache des images.

### Générer une image sans fenêtre

Le serveur MCP fonctionne aussi sous Linux pour ce parcours. Lancez le même script avec le Python de la venv sur la plateforme choisie. Installez `Pillow==13.0.0` et utilisez les prérequis du bac décrits dans la section image.

Sous Linux, installez `mcp==2.0.1` dans la venv image. Pour configurer le client MCP, donnez les chemins absolus de `.venv/bin/python` et de `scripts/akasha-mcp.py`. Le serveur choisit le backend de l’OS où tourne ce processus.

| Outil | Arguments | Résultat |
| --- | --- | --- |
| `image_start` | `prompt`, de 1 à 1 500 caractères | Identifiant `task_id` et mise en file |
| `image_status` | `task_id` | État, artefact à approuver ou verdict |
| `image_resume` | `task_id` | Nouvelle vérification du cache et reprise de la demande conservée |
| `image_result` | `task_id` | État structuré et, après réussite, PNG en contenu image MCP |

1. Appelez `image_start` avec la description dans `prompt`, puis suivez `image_status` avec le `task_id` retourné.
2. Si le statut est `awaiting_download_approval`, la réponse indique l’artefact, sa source, sa taille, sa licence et son SHA-256. Dans un terminal interactif, lancez `python -m akasha_brain.image_cli --prepare` et examinez chaque téléchargement séparément. Avec un cache personnalisé, indiquez le même dossier dans `--image-runs` pour MCP et `--runs` pour la CLI. L’agent reprend ensuite la demande initiale avec `image_resume`.
3. Une fois le statut `passed`, appelez `image_result`. Le client reçoit le verdict structuré et un contenu MCP `image/png`. Il peut enregistrer le PNG et comparer l’empreinte à `verdict.png.sha256`.

Les identifiants et les PNG restent disponibles pendant la durée de vie du processus MCP. Le client peut conserver le fichier qu’il reçoit.

Les états sont `waiting`, `running`, `awaiting_download_approval`, `passed` et `failed`. Une reprise admise conserve le même `task_id` et la description initiale. `wall_s` mesure la dernière tentative exécutée. Les accords sont recueillis dans la CLI interactive, avec un reçu distinct pour chaque artefact téléchargé.

Le registre des spécialistes associe une capacité à une modalité, un moteur, un contrat et une réservation de mémoire modèle. Le verdict MCP indique dans `routing` le spécialiste image retenu et le motif de sélection. La reprise OCR enregistre les mêmes champs dans le diagnostic local, avec la réservation ONNX Runtime. [Registre](akasha_brain/specialists.json) · [Rejeux G5](bench/results/specialist-routing-g5-v1.json)

Pour un cache personnalisé sous Windows, configurez le serveur avec `"--image-runs", "D:/cache/akasha-images"`, puis lancez cette commande dans un terminal.

```powershell
.\.venv\Scripts\python.exe -m akasha_brain.image_cli --prepare `
    --runs 'D:/cache/akasha-images' --python-runtime $pythonPortable
```

Sous Linux, configurez `--image-runs` avec le même chemin absolu que `--runs` dans cette commande.

```bash
./.venv/bin/python -m akasha_brain.image_cli --prepare --runs "$HOME/AkashaBrain/runs"
```

`--prepare` vérifie et complète les artefacts après les accords. L’appel `image_resume` suivant effectue la qualification si nécessaire, puis génère le selfie dans un bac neuf. Avec `--project`, choisissez un cache extérieur au projet configuré.

Avec le moteur déjà qualifié en cache, le client MCP a récupéré le selfie vérifié en **50,2 s** dans Windows Sandbox et en **29,7 s** sous Ubuntu WSL2 avec Bubblewrap. Les deux bacs étaient sans fenêtre et hors ligne. Le client a recalculé le SHA-256 des PNG et l’a comparé au verdict. [Relevé des rejeux](bench/results/image-mcp-headless-v1.json)

Dans les deux rejeux à cache vide, le refus du moteur a bloqué l’installation. L’accord pour le moteur a permis son installation, puis les poids ont attendu un accord distinct. Les réponses ont été simulées dans la CLI et les artefacts déjà approuvés ont été fournis par une source locale. Deux reçus distincts ont été vérifiés à chaque rejeu.

`image_resume` a repris la demande de selfie avec le même identifiant de tâche. Le client a reçu le verdict `passed` et confirmé le SHA-256 du PNG sur chaque plateforme. Le temps total, qualification comprise, était de **100,9 s** dans Windows Sandbox et **63,9 s** sous Ubuntu WSL2. [Relevé des rejeux à cache vide](bench/results/image-mcp-cold-cache-v1.json)

### Préparer un diff sur un projet réel

Ajoutez `"--project", "D:/chemin/vers/le-projet"` aux `args` du serveur MCP. Ce dossier détermine le projet accessible à l’agent. Le répertoire des propositions doit se trouver en dehors de ce projet.

1. Utilisez `project_inspect` avec un chemin relatif pour lire le code nécessaire.
2. Appelez `project_prepare` avec `target`, le texte UTF-8 `replacement`, le script de test `test` et, si nécessaire, les chemins relatifs `inputs`. Le serveur teste ce remplacement dans une copie isolée dans Windows Sandbox et renvoie `proposal_id`.
3. Appelez `project_status` avec cet identifiant. Une proposition validée renvoie `awaiting_approval`, le diff vérifié, son SHA-256, le verdict du bac et `proposal_path`.
4. Dans **Proposition du projet**, choisissez le dossier du projet et ouvrez `proposal_path`. Examinez le diff, cochez **J’approuve ce diff pour ce projet**, puis cliquez sur **Appliquer le diff**. L’exécuteur vérifie l’accord et l’état du projet avant le remplacement.

Sur un projet jetable, un client MCP a récupéré le diff vérifié dans Windows Sandbox et le même verdict après reconnexion. La fenêtre Windows a refusé l’application sans accord, puis appliqué le diff après approbation explicite. Le journal contient les deux décisions, et l’index et le commit Git du projet ont été préservés. [Relevé de validation](bench/results/mcp-real-project-v1.json)

### Transcrire un enregistrement français (pilote G7, Windows)

Sélectionnez le projet qui contient l’enregistrement et écrivez `Transcris reunion.wav` dans la conversation. Via MCP, lancez le serveur avec `--project` et appelez `audio_transcribe` avec `{"file":"reunion.wav"}`. Le pilote accepte les fichiers WAV PCM ou FLAC mono, 16 bits, 16 kHz, jusqu’à deux minutes.

Au premier enregistrement parlé, Akasha demande deux accords si le cache est vide. Le premier porte sur l’archive Windows CPU de whisper.cpp et le second sur les poids multilingues small. Chaque demande indique la source, la licence, la taille et l’empreinte SHA-256. Dans le bureau, choisissez **Autoriser ce téléchargement** ou **Refuser**. Saisissez **Annuler** pour interrompre la demande en cours. Via MCP, le client doit pouvoir présenter un formulaire d’accord.

Akasha vérifie les fichiers reçus, fait transcrire un extrait français de référence sur CPU dans Windows Sandbox et reprend le fichier demandé. Une fois le profil qualifié, la transcription fonctionne hors ligne et les deux interfaces réutilisent le cache après redémarrage. Le cache par défaut est `%LOCALAPPDATA%\AkashaBrain\whisper-small`. Pour utiliser un autre dossier hors du projet, indiquez son chemin absolu dans `AKASHA_WHISPER_CACHE` ou dans `%LOCALAPPDATA%\AkashaBrain\whisper-cache.txt`. [Rejeu Windows à cache vide](bench/results/g7-whisper-cold-cache-v1.json)

Pour activer CUDA, indiquez le chemin absolu du cache GPU dans `AKASHA_WHISPER_GPU_CACHE` ou dans `%LOCALAPPDATA%\AkashaBrain\whisper-gpu-cache.txt`. Son sous-dossier `whisper/Release` contient le serveur et les DLL du paquet Windows CUDA 12.4 de whisper.cpp v1.8.3. Les deux interfaces partagent la même instance pour un même projet. Le bureau affiche **GPU à chaud** lors de sa réutilisation. Le pilote libère le modèle après deux minutes d’inactivité, lors d’un changement de projet de transcription ou lorsqu’une transcription CPU, une vérification de projet, Notes, l’OCR ou la génération d’image Windows a besoin du bac. Le serveur écoute uniquement dans le bac. [Version du moteur](https://github.com/ggml-org/whisper.cpp/releases/tag/v1.8.3)

Si CUDA est indisponible ou si le budget vidéo est insuffisant, la demande est rejouée sur CPU dans le bac. MCP indique le périphérique dans `execution.device`, la réutilisation dans `execution.reused` et le motif du repli dans `execution.fallback_reason`. Les deux chemins appliquent les mêmes seuils de confiance aux jetons du segment. [Rejeu du bureau, de MCP et du repli CPU](bench/results/g7-resident-gpu-v1.json)

Le panneau affiche les horaires et la mention **À vérifier** devant chaque passage incertain. MCP renvoie les mêmes passages avec `start_ms`, `end_ms`, `uncertain` et `reasons`. Le silence numérique d’un WAV produit un texte vide. Pour vérifier un nom propre, réécoutez le passage indiqué. [Corpus et références](bench/corpora/g7-fr-pilot-v2/manifest.json) · [Résultats du pilote](bench/results/g7-whisper-pilot-v2.json)

Pour obtenir le compte rendu, écrivez `Résume la réunion reunion.wav` dans le bureau ou appelez `audio_meeting_minutes` avec `{"file":"reunion.wav"}` via MCP. Le résumé, les décisions et les actions citent le fichier et les bornes du passage. MCP fournit aussi les indices des segments dans `source.segment_indices`. Le compte rendu sélectionne des phrases de la transcription française. Une action formulée à la première personne sans nom porte la mention **Attribution à vérifier**. Un passage marqué incertain par Whisper conserve son avertissement dans le compte rendu. [Essai sur une réunion à deux voix](bench/results/g7-meeting-v1.json)

### Lire une réponse dans le bureau Windows

**Lire la réponse** lit la dernière réponse affichée en français. Avec le profil CUDA installé, Vivian (Qwen3-TTS CustomVoice 1.7B) commence à parler dès les premiers blocs audio et le modèle reste chargé pour les demandes suivantes. Le ton conversationnel `reference` s’applique par défaut, y compris aux réponses qui se terminent par une question. Une lecture explicitement informative, par exemple un compte rendu ou un résumé de projet, utilise `sobre` si elle ne contient aucune question. **Arrêter** interrompt la préparation ou la lecture et vide le son en attente.

Si Vivian est indisponible avant le début de la lecture, le bureau affiche le repli vers la voix française SIWIS de Piper sur CPU. À la première utilisation de Piper, le bureau demande un accord pour chacun des trois fichiers manquants, vérifie leurs empreintes et les conserve dans le cache personnel. [Essais de voix](bench/corpora/g8-streaming-v1/README.md) · [Contrôle du bouton et de l’arrêt](bench/results/g8-vivian-desktop-v1.json)

Sur la RTX 4080 SUPER du banc, le premier passage audible au curseur audio Windows a pris 13,91 s à froid et 0,324 s en médiane sur trois lectures à chaud. L’arrêt pendant la parole a fermé la sortie en 19 ms. La lecture suivante a réutilisé le même processus. Le bureau libère le modèle après deux minutes d’inactivité.

Pour utiliser une installation locale de Vivian, indiquer le chemin absolu de son dossier dans `%LOCALAPPDATA%\AkashaBrain\qwen-voice-home.txt` (ou `AKASHA_QWEN_HOME`). Ce dossier de confiance contient l’interpréteur `env\Scripts\python.exe` avec `faster-qwen3-tts==0.3.2`, `qwen-tts==0.1.1` et PyTorch CUDA, ainsi que `models\0c0e3051f131929182e2c023b9537f8b1c68adfe\` avec les poids et le tokenizer qualifiés. Le bouton utilise les fichiers locaux. [Révision du modèle](https://huggingface.co/Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice/tree/0c0e3051f131929182e2c023b9537f8b1c68adfe)

### Dicter une demande dans le bureau Windows

**Dicter au micro** démarre une capture avec votre accord. Arrêtez la capture pour transcrire. **Importer un message vocal…** accepte aussi un WAV ou un FLAC du projet sélectionné. Whisper place le texte dans le champ de saisie. Vous pouvez corriger le brouillon, l’effacer ou choisir **Envoyer**. Pour examiner les propos d’un enregistrement comme document, utilisez la commande de transcription ou de compte rendu G7.

### Consulter une page publique

Collez une URL HTTPS dans la conversation. Après accord, le bureau affiche un extrait daté du texte public. Dans la même session, « Que dit cette page ? » reprend la dernière URL avec un nouvel accord. Le premier lecteur accepte une seule destination par demande et des réponses statiques de taille bornée. [Qualification Windows de G10](bench/results/g10-web-qualification.md)

### Compétences généralistes dans la conversation Windows

Sélectionnez un dossier dans la conversation. Pour essayer la lecture sourcée avec des documents fictifs, saisissez `Lance la démo du dossier local`.

| Besoin | Exemple à saisir |
| --- | --- |
| Rechercher un passage | `Question sur ce dossier : quand se renouvelle l’abonnement ?` |
| Ouvrir la source dans la conversation | `Ouvre source "abonnement.md" ligne 3` ou `Ouvre source "abonnement.pdf" page 1` |
| Résumer ou comparer des versions | `Résume "avant.md"` ou `Compare les documents "avant.md" et "après.md"` |
| Repérer les doublons et préparer un classement | `Organise ce dossier` puis, par exemple, `Propose le déplacement de "note.txt" vers "documents/note.txt"` |
| Comparer des exports | `Compare les CSV "janvier.csv" et "février.csv" par clé id total montant par catégorie` |
| Vérifier une information publique | `Compare ces pages sur le tarif : https://exemple.fr/a et https://exemple.fr/b` |
| Créer un plan d’action modifiable | `Coller des notes` ou `Plan d’action depuis "réunion.md"` ou `Plan d’action depuis "réunion.wav"` |
| Retenir une préférence de rendu | `Retiens perso format de compte rendu = tableau` ou `Retiens projet décision de suivi = Revue le lundi` |

La lecture locale cite les passages extraits. Pour lire les PDF avec une couche texte, installez `pypdf` dans la venv avec `.\.venv\Scripts\python.exe -m pip install pypdf`. Les pages sans texte extractible sont signalées. L’audio réutilise la transcription locale WAV ou FLAC et ses conditions d’installation.

Le classement propose des destinations dans des sous-dossiers existants. Confirmez chaque déplacement dans la conversation. `Annule le dernier classement` présente le trajet inverse pour confirmation. L’historique d’annulation couvre la conversation ouverte.

Pour rejouer les vérifications d’un projet, utilisez `Retiens projet vérifications habituelles = tests en bac`, puis `Relance les vérifications habituelles de ce projet`. La vérification statique précède la proposition de lancement des tests.

### Connecter un service

Pour les services HTTPS déclarés, lancez `python -m akasha_brain.service_cli list` dans l’environnement du projet. La commande décrit les opérations et leurs schémas. Utilisez `--registry chemin.json` avant la sous-commande pour choisir un catalogue d’adaptateurs installé par l’opérateur. `session` crée une session et `connect --help` décrit la destination, le certificat, l’identité, les portées et la durée à autoriser. Une connexion à clé API utilise le coffre Windows. Chaque appel requiert l’accord réseau et une écriture requiert aussi un accord d’effet. `status`, `renew` et `revoke` gèrent la connexion. Le catalogue fourni déclare deux services de qualification. [Déclarations](akasha_brain/service_adapters.json) · [Rejeu des connexions](bench/results/service-connections-g11.json)

Pour rejouer la qualification sur Windows depuis la racine du dépôt, utilisez l’environnement hôte ci-dessus et laissez libres les ports locaux 38471 et 38472. Le banc démarre les fournisseurs de test et utilise une clé temporaire dans le Gestionnaire d’identification Windows.

```powershell
.\.venv\Scripts\python.exe -m bench.run_service_connections --output-dir (Join-Path $env:TEMP 'akasha-g11-releve')
.\.venv\Scripts\python.exe -m pytest -q tests contracts
```

### Consulter les statistiques d’une chaîne YouTube

Pour un essai sur Windows, créez ou choisissez un projet Google Cloud dédié à Akasha et activez **YouTube Analytics API**. Dans **Google Auth Platform**, configurez l’écran de consentement et ajoutez le compte qui gère la chaîne aux utilisateurs de test si le projet est en mode test. Créez ensuite un client OAuth de type **Application de bureau**, puis téléchargez son JSON hors du dépôt. Relevez l’identifiant de la chaîne qui commence par `UC`. [Client OAuth de bureau](https://developers.google.com/identity/protocols/oauth2/native-app) · [Configuration YouTube](https://developers.google.com/youtube/reporting/guides/authorization)

Créez une session dédiée. Après `connect`, confirmez avec `ENVOYER` et autorisez la chaîne dans le navigateur Google. La commande vérifie l’accès à la chaîne choisie et renvoie l’identifiant de la connexion.

```powershell
$g12Session = (.\.venv\Scripts\python.exe -m akasha_brain.service_cli session | ConvertFrom-Json).session
$g12Client = 'C:\chemin\client_secret.json'
$g12Channel = 'UC...'
$g12Connection = (.\.venv\Scripts\python.exe -m akasha_brain.service_cli youtube connect --session $g12Session --client $g12Client --channel $g12Channel | ConvertFrom-Json).connection
.\.venv\Scripts\python.exe -m akasha_brain.service_cli youtube report --session $g12Session --connection $g12Connection
```

Confirmez la lecture avec `ENVOYER`. Le JSON indique les vues, les minutes de visionnage estimées, les 28 dates demandées et les jours renvoyés par Google. Les totaux portent sur les jours renvoyés. `coverage` indique si la période est complète, partielle ou vide. Utilisez `--end-date AAAA-MM-JJ` pour comparer exactement la même période dans YouTube Studio. La date par défaut utilise le dernier jour révolu à 08 h UTC, afin que la journée du Pacifique soit terminée toute l’année. Le jeton de renouvellement est conservé dans le coffre Windows de la session, suivant sa politique de durée de vie. Chaque lecture obtient un jeton d’accès temporaire utilisé en mémoire. [Rapports YouTube Analytics](https://developers.google.com/youtube/analytics/reference/reports/query)

```powershell
.\.venv\Scripts\python.exe -m akasha_brain.service_cli youtube revoke --session $g12Session --connection $g12Connection
.\.venv\Scripts\python.exe -m akasha_brain.service_cli youtube status --session $g12Session --connection $g12Connection
.\.venv\Scripts\python.exe -m akasha_brain.service_cli youtube report --session $g12Session --connection $g12Connection
```

Confirmez la révocation avec `ENVOYER`. Google retire les autorisations précédemment accordées à ce projet OAuth. Après confirmation de Google et effacement du jeton du coffre, l’état est `revoked` et le dernier appel échoue avec `connection_revoked`. En cas d’échec chez Google, l’état `revocation_pending` bloque déjà les lectures et permet de réessayer `revoke`. Si le jeton a expiré dans le coffre, retirez l’autorisation depuis le compte Google. [Révocation Google](https://developers.google.com/identity/protocols/oauth2/native-app#tokenrevoke)

Dans la conversation Windows, choisissez **Connecter YouTube…** dans la session voulue. Indiquez l’identifiant UC de la chaîne et choisissez le JSON OAuth. Cliquez sur **Ouvrir Google**, puis autorisez la chaîne dans le navigateur. De retour dans Akasha, écrivez « Donne-moi les vues et le temps de visionnage de ma chaîne sur 28 jours ». L’accord de lecture affiche la chaîne et les dates demandées. Ajoutez « jusqu’au AAAA-MM-JJ » pour choisir la date de fin. Le rapport signale les périodes partielles et indique les jours reçus et la source.

Pour retirer l’accès, écrivez « Révoque l’accès à ma chaîne YouTube », puis confirmez. Si plusieurs chaînes sont autorisées dans la session, incluez l’identifiant UC dans la demande de lecture ou de révocation.

[Rejeu Windows et résultats anonymisés](bench/results/g13-youtube-desktop-cloture.md)

### Validation de la conversation et du serveur MCP

Le 17 novembre 2026, le parcours lancé depuis la conversation a renvoyé quatre tests réussis et un verdict SQLite positif en **46,916 s**. Un client MCP local a lancé le parcours Rbitnet CPU et RapidOCR et a reçu le verdict `passed` en **138,147 s**, avec quatre tests réussis et la persistance confirmée après relance. Les 797 octets du diff renvoyé correspondent au premier diff appliqué et vérifié dans le bac. Les deux Windows Sandbox ont été arrêtés. [Relevé des deux essais](bench/results/windows-interface-mcp-notes-v1.json)

## Validation de Notes depuis un checkout propre

Le 17 novembre 2026, les deux parcours ont été rejoués depuis `main` à la révision `4ee3eff`, avec un environnement Conda et une venv neufs et le Python portable préparé selon les étapes ci-dessus. Chaque parcours a utilisé un Windows Sandbox neuf. [Révision testée](https://github.com/azerothl/akasha-brain/commit/4ee3eff1b20f14877fd528920933b7c69e4100f9)

| Parcours | Étapes | Tests | Vérification de la persistance | Durée totale |
| --- | ---: | ---: | --- | ---: |
| Référence fixe en ligne de commande | 3/3 | 4/4 | SQLite, code de sortie 0 | 49,717 s |
| Bouton **Lancer Notes** avec Rbitnet CPU et RapidOCR | 4/4 | 4/4 | SQLite, code de sortie 0, puis note retrouvée par RapidOCR et confirmée dans SQLite après relance | 124,032 s |

Dans le parcours complet, le premier diff Rbitnet, obtenu avec la graine 742, a été appliqué dans le bac et son empreinte a été vérifiée. Les deux bacs ont été arrêtés et le checkout de validation est resté propre.

## Documents

- [Spécification d’architecture](docs/architecture/brain-system-spec.md) — capacités, contrats, mémoire, évolution et autorisations.
- [Notes de recherche](docs/research/research-notes.md) — bibliographie annotée et implications pour le système.
- [Plan de développement](docs/plans/development-plan.md) — étapes et critères du MVP.
- [Validation du graphe complet Notes](docs/plans/phase1_status.md#graphe-complet-rbitnet-cpu-et-rapidocr-v2) et [configuration de l’évolution intégrée](docs/plans/phase6_status.md#raccordement-à-linterface-desktop).
- [Profil des bacs et export PNG](bench/harness/sandbox_profile.md#exécution-image-sans-fenêtre-sur-windows-et-linux) — contrôles de confinement et transport des images.
