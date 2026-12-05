# Couche de sécurité locale du middleware

Cette couche complète le pipeline sans remplacer ses décisions déterministes.
Elle ne modifie ni les documents, ni leurs hashes, ni les preuves publiées sur
Corda ou Hedera.

## Contrôles inclus

- `PdfSecurityAgent` inspecte localement les PDFs dans un processus séparé avec
  un délai maximal, des limites de taille, de pages, d'objets et de texte. Il
  recherche les actions JavaScript/de lancement et les pièces jointes intégrées.
  Un PDF chiffré, malformé, trop complexe ou sans texte extractible est bloqué
  pour revue manuelle. Ce n'est pas un antivirus ni un bac à sable OS complet.
- `PrivacyGuardAgent` utilise les recognizers Presidio locaux pour des formats
  courants (courriel, téléphone tunisien, CIN, date de naissance) et des champs
  explicitement étiquetés comme nom/prénom/patient. Le contrôle porte sur les
  PDFs et sur les enregistrements JSON après pseudonymisation. Il ne conserve ni
  n'expose les extraits détectés. Un résultat positif bloque l'enregistrement
  Corda.
- `AnomalyDetectionAgent` enregistre uniquement le type d'événement, le statut,
  l'identifiant pseudonyme du cas et l'heure. Des règles signalent les rafales
  de téléversements et d'échecs ; Isolation Forest est utilisé après 30
  événements d'historique disponibles.
- `OllamaIncidentAgent` envoie au serveur Ollama local seulement des statuts,
  hashes et identifiants techniques autorisés. L'URL est limitée à localhost ou
  une adresse loopback et les proxies d'environnement sont désactivés. L'agent
  ne reçoit aucun PDF, texte médical, clé ou outil permettant de modifier Corda
  ou Hedera. Ses recommandations ne déclenchent aucune action automatique.

## Configuration et lancement

1. Installer Ollama séparément, démarrer son serveur local et télécharger le
   modèle configuré. Le défaut du dépôt est `llama3.1:8b`.
2. Dans `.env`, configurer `OLLAMA_BASE_URL` sur
   `http://127.0.0.1:11434`, choisir `OLLAMA_MODEL` et ajuster
   `OLLAMA_TIMEOUT_S` (1 à 600 secondes, 120 par défaut).
3. Définir `SECURITY_ADMIN_KEY` avec une valeur aléatoire. Les routes de lecture
   `/security/alerts` et `/security/incidents` refusent l'accès si la clé manque.
   Fournir la clé via l'en-tête `X-Security-Admin-Key`. Sous PowerShell, par
   exemple :

   ```powershell
   Invoke-RestMethod http://localhost:8000/security/alerts `
     -Headers @{ "X-Security-Admin-Key" = $env:SECURITY_ADMIN_KEY }
   ```
4. Installer les dépendances middleware et lancer les tests avec :

   ```powershell
   cd middleware
   pip install -r requirements-dev.txt
   python -m pytest
   ```

Si Ollama est arrêté ou ne renvoie pas un rapport conforme, l'incident apparaît
avec l'état `UNAVAILABLE` ; l'échec n'est pas présenté comme une analyse réussie.
Les incidents sont consultables via `/security/incidents`.

## Limites importantes

- Le middleware actuel ne dispose pas d'une authentification utilisateur
  applicative. Les seuils d'anomalie sont donc globaux et ne prétendent pas
  détecter les actions d'un même utilisateur. Ajouter une identité fiable avant
  de créer des profils comportementaux.
- L'analyse textuelle ne couvre pas les PDFs image/scannés : ceux-ci sont
  bloqués jusqu'à une intégration OCR locale avec limites de ressources.
- Les contrôles statiques et recognizers de motifs ne constituent pas une
  certification antivirus, une garantie de confidentialité ou une validation
  clinique. Les détections doivent être évaluées sur des données fictives.
- Le processus PDF est borné en durée, taille et nombre d'objets, mais n'est pas
  isolé par un bac à sable du système d'exploitation et n'a pas de limite mémoire
  OS dédiée.
- Les routes de démonstration existantes et la configuration CORS doivent être
  durcies avant tout déploiement avec de vraies données médicales.
