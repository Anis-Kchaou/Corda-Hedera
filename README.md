# MedProof : interopérabilité Corda ↔ Hedera pour l'intégrité de données médicales

Prototype pédagogique (données **fictives uniquement**). Un document médical reste stocké
hors chaîne ; son empreinte SHA-256 est enregistrée sur **Corda** (réseau privé permissionné),
puis une preuve signée est publiée sur **Hedera** (réseau public). La vérification compare
trois empreintes (recalculée, Corda, Hedera) : `VALID`, `MODIFIED`, `INCONSISTENT` ou `MISSING`.

```
PDF → SHA-256 → stockage hors chaîne → Corda (Hospital → Laboratory) → middleware → preuve signée → Hedera
                                                                     ↑
                                   vérification : hash recalculé vs Corda vs Hedera
```

## Structure

| Dossier | Contenu |
| --- | --- |
| `corda/` | CorDapp Java (State, Contract, Flows) + pont REST Spring Boot (`clients/`) |
| `middleware/` | Python / FastAPI : hachage, pipeline Corda → Hedera, signature des preuves, vérification, tests |
| `dashboard/` | Interface Next.js (tableau de bord, enregistrement, vérification) |
| `scripts/` | Création du topic Hedera, génération des secrets, chargement du `.env` |
| `data/` | Stockage hors chaîne des PDF et base de synchronisation (jamais commités) |
| `docs/` | Architecture, format des preuves, guide Corda |

La couche de sécurité locale du middleware est décrite dans
[`docs/security-layer.md`](docs/security-layer.md).

---

## Étape 0 — Prérequis

| Outil | Version | Vérifier avec |
| --- | --- | --- |
| Python | 3.11 ou plus | `python --version` |
| JDK | **17** (Temurin conseillé) | `java -version` |
| Node.js | **24** (22.12 minimum) | `node -v` |
| Git | récent | `git --version` |

- **Mode réel uniquement :** un compte Hedera **Testnet** (gratuit) créé sur le portail Hedera, avec
  son *Account ID* (`0.0.xxxxx`) et sa clé privée.
- Le chemin du projet ne doit contenir ni `&` ni caractère spécial (`gradlew.bat` plante sinon).
- **Windows :** autoriser les scripts PowerShell une fois pour toutes (nécessaire pour activer
  le venv et charger le `.env`) :
  ```powershell
  Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned
  ```

> Les commandes ci-dessous sont pour **PowerShell (Windows)**. Sous Linux/macOS, remplacer
> `.venv\Scripts\Activate.ps1` par `source .venv/bin/activate` et `gradlew.bat` par `./gradlew`.

---

## Étape 1 — Installer le middleware

```powershell
git clone <url-du-depot> Corda-Hedera
cd Corda-Hedera\middleware
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
pytest                      # tous les tests doivent passer (mocks, aucun réseau requis)
```

---

## Étape 2 — Configurer le fichier `.env`

Le fichier `.env` contient la configuration **et les secrets**. Il est ignoré par Git :
**ne jamais le commiter, ne jamais l'envoyer par message.**

### 2.1 Créer le fichier

Depuis la racine du projet :
```powershell
Copy-Item .env.example .env
```

### 2.2 Choisir le mode

| Mode | Réglage dans `.env` | Ce qu'il faut lancer |
| --- | --- | --- |
| **Démo (tout simulé)** | `USE_MOCKS=true` | middleware + dashboard |
| **Corda réel, Hedera simulé** | `USE_MOCKS=false`, `USE_MOCK_CORDA=false`, `USE_MOCK_HEDERA=true` | nœuds Corda + pont + middleware + dashboard |
| **Tout réel** | `USE_MOCKS=false`, `USE_MOCK_CORDA=false`, `USE_MOCK_HEDERA=false` | tout + compte Hedera |

En mode démo, les secrets ci-dessous sont facultatifs : **passer directement à l'étape 6**.

### 2.3 Générer les secrets

Venv du middleware actif, depuis la racine :
```powershell
python scripts\generate_security_keys.py
```
Le script affiche trois lignes : les copier dans `.env` à la place des lignes vides du même nom.

| Variable | Rôle | Utilisée par |
| --- | --- | --- |
| `PROOF_SIGNING_KEY` | Clé Ed25519 qui **signe chaque preuve** publiée sur Hedera | middleware |
| `CORDA_BRIDGE_API_KEY` | Secret partagé : en-tête `X-Bridge-Key` exigé par le pont Corda | middleware **et** pont |
| `CORDA_RPC_PASSWORD` | Mot de passe de l'utilisateur RPC `bridge` du nœud Hospital | `deployNodes` **et** pont |

La dernière ligne affichée (clé publique) n'est pas un secret : elle permet à un tiers de vérifier
les preuves ; le middleware la sert aussi sur `GET /proofs/public-key`.

### 2.4 Renseigner le compte Hedera (mode « tout réel »)

```
HEDERA_ACCOUNT_ID=0.0.xxxxx          # Account ID du portail Hedera
HEDERA_PRIVATE_KEY=302e...           # clé privée au format DER hexadécimal (commence par 302e ou 3030)
MIRROR_NODE_URL=https://testnet.mirrornode.hedera.com
```

### 2.5 Créer le topic Hedera (mode « tout réel », une seule fois)

Le topic est créé avec une *submit key* : Hedera refuse tout message qui n'est pas signé par
votre compte, donc personne d'autre ne peut y publier de fausses preuves.

```powershell
python scripts\create_hedera_topic.py
```
Copier l'identifiant affiché (`0.0.xxxxxxx`) dans `HEDERA_TOPIC_ID=`.

> Ce script a besoin des ports **50211/50212** vers les nœuds Hedera. Certains réseaux
> (université, entreprise) les bloquent : voir *Dépannage*.

### 2.6 Exemple de `.env` complet (mode « tout réel »)

```
USE_MOCKS=false
USE_MOCK_CORDA=false
USE_MOCK_HEDERA=false
STORAGE_DIR=../data/storage
SYNC_DB_PATH=../data/sync.db
POLL_INTERVAL_S=2

HEDERA_ACCOUNT_ID=0.0.1234567
HEDERA_PRIVATE_KEY=<votre clé privée>
HEDERA_TOPIC_ID=0.0.7654321
MIRROR_NODE_URL=https://testnet.mirrornode.hedera.com

CORDA_BRIDGE_URL=http://localhost:10050

PROOF_SIGNING_KEY=<généré à l'étape 2.3>
CORDA_BRIDGE_API_KEY=<généré à l'étape 2.3>
CORDA_RPC_PASSWORD=<généré à l'étape 2.3>
```

`STORAGE_DIR` et `SYNC_DB_PATH` sont relatifs au dossier `middleware/` (d'où on lance `uvicorn`).

> **Changement de topic :** si vous recréez un topic, déplacez l'ancienne base
> (`data\sync.db` → `data\sync-old.db`) : ses numéros de séquence pointent vers l'ancien topic.

### 2.7 Charger le `.env` dans chaque terminal

Le middleware et le pont Corda lisent les **variables d'environnement**, pas le fichier.
Dans **chaque** terminal PowerShell utilisé aux étapes 3 à 5 :
```powershell
. D:\chemin\vers\Corda-Hedera\scripts\load-env.ps1
```
Le point au début est obligatoire. Le script affiche une ligne `... loaded` par variable.
Après toute modification du `.env`, relancer cette commande puis le service concerné.

---

## Étape 3 — Lancer le réseau Corda (terminal 1)

*(Ignorer en mode démo.)*

```powershell
cd Corda-Hedera
. .\scripts\load-env.ps1
cd corda
.\gradlew.bat deployNodes
.\build\nodes\runnodes.bat
```
- `deployNodes` construit 3 nœuds (Notary, Hospital, Laboratory). Il **efface les données Corda**
  existantes : à refaire seulement après un changement du code Corda ou de `CORDA_RPC_PASSWORD`.
- `runnodes.bat` ouvre 3 fenêtres : attendre **« started up and registered »** dans Hospital et
  Laboratory, puis les laisser ouvertes.

## Étape 4 — Lancer le pont Corda (terminal 2)

*(Ignorer en mode démo.)*

```powershell
cd Corda-Hedera
. .\scripts\load-env.ps1
cd corda
.\gradlew.bat runTemplateServer
```
Attendre **« Tomcat started on port 10050 »** (Gradle reste affiché vers 85 % : c'est normal).

Vérification (le pont refuse les requêtes sans clé) :
```powershell
curl.exe http://localhost:10050/events                                             # → 401
curl.exe -H "X-Bridge-Key: $env:CORDA_BRIDGE_API_KEY" http://localhost:10050/events # → {"events":[...]}
```

## Étape 5 — Lancer le middleware (terminal 3)

```powershell
cd Corda-Hedera
. .\scripts\load-env.ps1
cd middleware
.\.venv\Scripts\Activate.ps1
uvicorn app.main:app --port 8000
```
Vérifier dans le navigateur :
- http://localhost:8000/health : mode de Corda (`mock` ou `bridge`) et de Hedera (`mock` ou `testnet`)
- http://localhost:8000/proofs/public-key : clé publique de vérification des preuves
- http://localhost:8000/docs : documentation interactive de l'API

## Étape 6 — Lancer le dashboard (terminal 4)

Première fois seulement :
```powershell
cd Corda-Hedera\dashboard
npm install
Copy-Item .env.example .env
node -e "console.log(require('node:crypto').randomBytes(32).toString('hex'))"
```
Coller la valeur affichée après `PAYLOAD_SECRET=` dans **`dashboard\.env`** (fichier distinct
du `.env` racine). `MEDPROOF_API_URL=http://127.0.0.1:8000` doit pointer vers le middleware.

Ensuite, à chaque fois :
```powershell
npm run dev
```
Ouvrir **http://localhost:3000**.

## Étape 7 — Tester le scénario complet

1. **Upload & register** : déposer un PDF (par exemple `data\integration-test.pdf`) → un Case ID et
   une empreinte SHA-256 s'affichent.
2. **Synchronization** : la ligne passe à `PUBLISHED` avec un numéro de séquence Hedera
   (bouton « Run synchronization » pour forcer un cycle).
3. **Verify PDF** : même fichier + même Case ID → **`VALID`** (empreintes identiques et signature
   de la preuve valide).
4. **Verify PDF** avec un autre PDF et le même Case ID → **`MODIFIED`**.
5. En mode réel, les preuves sont visibles publiquement sur HashScan (réseau testnet, topic
   `HEDERA_TOPIC_ID`).

Ordre de démarrage à retenir : **nœuds Corda → pont → middleware → dashboard**.

---

## Sécurité en place

- Seule l'**empreinte** du document quitte le stockage local ; aucune donnée médicale sur les chaînes.
- **Preuves signées (Ed25519)** : une preuve absente, modifiée ou signée par une autre clé donne
  `INCONSISTENT` (champ `proof_signature` dans le résultat de vérification).
- **Topic Hedera protégé** par une *submit key* : seul le compte du middleware peut y publier.
- **Pont Corda** : n'écoute que sur `127.0.0.1`, exige l'en-tête `X-Bridge-Key` (comparaison à
  temps constant) et refuse de démarrer sans clé.
- **Moindre privilège RPC** : l'utilisateur `bridge` ne peut lancer que les 2 flows MedProof et
  3 requêtes de lecture ; le Laboratory n'a qu'un accès en lecture.
- **Aucun secret dans le code** : tout passe par `.env` / variables d'environnement.

---

## Dépannage

| Symptôme | Cause | Solution |
| --- | --- | --- |
| `running scripts is disabled on this system` | Politique d'exécution PowerShell | `Set-ExecutionPolicy -Scope CurrentUser -ExecutionPolicy RemoteSigned` |
| `Set CORDA_RPC_PASSWORD...` pendant `deployNodes` | `.env` non chargé dans ce terminal | `. .\scripts\load-env.ps1` (avec le point) |
| `CORDA_BRIDGE_API_KEY est requis` / `PROOF_SIGNING_KEY est requis` | Variable vide ou `.env` non chargé | Compléter le `.env` (étape 2.3) puis le recharger |
| `CORDA_BRIDGE_API_KEY manquant ou trop court` (pont) | Clé absente ou < 32 caractères | Régénérer avec `generate_security_keys.py` |
| `PermissionException` dans les logs du pont | Appel RPC non autorisé pour `bridge` | Ajouter la permission à `bridgePermissions` dans `corda/build.gradle`, puis `deployNodes` |
| `Pont Corda injoignable` | Pont ou nœuds pas encore démarrés | Respecter l'ordre des étapes 3 → 4 → 5 |
| `TimeoutError` en créant le topic / documents bloqués en `PENDING` | Le réseau bloque les ports 50211/50212 | `Test-NetConnection 34.94.106.61 -Port 50211` doit réussir ; sinon changer de réseau (partage de connexion du téléphone), utiliser un VPN, ou vérifier l'antivirus. En attendant : `USE_MOCK_HEDERA=true` |
| `Failed to resolve 'testnet.mirrornode.hedera.com'` | Problème DNS / pas d'accès Internet | `Test-NetConnection testnet.mirrornode.hedera.com -Port 443` doit réussir |
| Dashboard : `require() of ES Module ... magic-string ... not supported` | Node.js trop ancien dans ce terminal | `node -v` doit afficher v24 ; fermer complètement VS Code, le rouvrir, supprimer `dashboard\.next`, relancer `npm run dev` |
| Vérification `INCONSISTENT` sur d'anciens documents après changement de topic | L'ancienne base pointe vers l'ancien topic | Déplacer `data\sync.db` et réenregistrer les documents |

Plus de détails : `docs/corda-guide.md` (réseau Corda), `docs/proof-format.md` (format des preuves).
