Built **The Lost & Found Detective** for PromptWars x NIAT!

Campus lost-and-found desks rely on disconnected spreadsheets where matching photos, descriptions, timestamps, and locations is slow and error-prone. To solve this, I engineered a FastAPI platform driven by five collaborating agents:

1. **Intake Agent**: Extracts attributes via multimodal Gemini JSON schemas, detects and blurs personal ID photos with Pillow, strips EXIF GPS data, splits public vs. private details, and computes embeddings once.
2. **Matching Agent**: Runs inline inside report creation with a timeout, pre-filtering by category, 14-day window, and haversine campus distance before scoring candidates with readable reasons.
3. **Verification Agent**: Generates 3 non-revealing questions from private details, enforces 3 attempts atomically, and routes sparse or failed claims to Security Desk review.
4. **Notification Agent**: Dispatches authenticated in-app alerts at every lifecycle stage.
5. **Recovery Coordinator Agent**: Enforces the state machine (`reported` to `returned`) and confirms one-time pickup codes at the Security Desk using a Secret Manager staff passcode.

Powered by **Google Gemini** (Vertex AI), **Cloud Firestore**, **Cloud Storage**, **Secret Manager**, **Cloud Logging**, and **Cloud Run**.

#PromptWars #GoogleCloud #Gemini #CloudRun #FastAPI #MultiAgentSystems
