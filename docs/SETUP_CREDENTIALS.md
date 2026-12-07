# OAuth & API Credentials Setup Guide

AutoPilot is designed to boot and run **100% free with zero credentials configured**. All local, file, web search, browser, desktop, content ideation, and scheduling tools work out of the box.

Social media publishing (YouTube, Instagram, X) and Google communications (Gmail, Google Calendar) are **key-gated**: if their environment variables are empty, AutoPilot returns a safe `{"configured": false, "required_env_vars": [...]}` response instead of crashing. Follow the steps below whenever you want to enable live publishing.

---

## 1. YouTube Data API v3 (Google Cloud Platform)

1. **Create a GCP Project:**
   - Go to [Google Cloud Console](https://console.cloud.google.com/) and click **New Project** (e.g., `AutoPilot-Agent`).
2. **Enable the API:**
   - Navigate to **APIs & Services -> Library**, search for **YouTube Data API v3**, and click **Enable**.
3. **Configure OAuth Consent Screen:**
   - Go to **APIs & Services -> OAuth consent screen**, select **External**, fill in App Name (`AutoPilot`) and your email, and add your Google account under **Test users**.
4. **Create OAuth 2.0 Client Credentials:**
   - Go to **APIs & Services -> Credentials -> Create Credentials -> OAuth client ID**.
   - Application type: **Web application**.
   - Add Authorized Redirect URI: `https://developers.google.com/oauthplayground` (and optionally `http://localhost:8000/oauth/youtube/callback`).
   - Copy your **Client ID** (`YOUTUBE_CLIENT_ID`) and **Client Secret** (`YOUTUBE_CLIENT_SECRET`).
5. **Generate a Refresh Token via OAuth 2.0 Playground:**
   - Open [Google OAuth 2.0 Playground](https://developers.google.com/oauthplayground/).
   - Click the gear icon (top right) -> check **Use your own OAuth credentials** -> paste your Client ID and Client Secret.
   - In Step 1, select **YouTube Data API v3** scopes:
     - `https://www.googleapis.com/auth/youtube.upload`
     - `https://www.googleapis.com/auth/youtube`
   - Click **Authorize APIs**, sign in with your test user, and click **Exchange authorization code for tokens**.
   - Copy the **Refresh token** (`YOUTUBE_REFRESH_TOKEN`).

---

## 2. Instagram Graph API (Meta for Developers)

> **Prerequisite:** Your Instagram account must be converted to a **Professional (Business or Creator)** account and linked to a **Facebook Page**.

1. **Create a Meta Developer App:**
   - Go to [Meta for Developers](https://developers.facebook.com/) -> **My Apps -> Create App**.
   - Choose **Other -> Business** and create the app.
2. **Add Instagram Graph API:**
   - In the App Dashboard, add the **Instagram Graph API** product.
   - Copy your **App ID** (`INSTAGRAM_APP_ID`) and **App Secret** (`INSTAGRAM_APP_SECRET`) from **App Settings -> Basic**.
3. **Generate a User Access Token:**
   - Open the [Graph API Explorer](https://developers.facebook.com/tools/explorer/), select your app, and grant permissions:
     - `instagram_basic`
     - `instagram_content_publish`
     - `pages_show_list`
     - `pages_read_engagement`
   - Click **Generate Access Token** and authorize your Facebook Page + Instagram Business account.
4. **Exchange for a Long-Lived Token (60 days):**
   - In Graph API Explorer or via `curl`, exchange your short-lived token using:
     ```
     GET https://graph.facebook.com/v19.0/oauth/access_token
       ?grant_type=fb_exchange_token
       &client_id={INSTAGRAM_APP_ID}
       &client_secret={INSTAGRAM_APP_SECRET}
       &fb_exchange_token={SHORT_LIVED_TOKEN}
     ```
   - Save the resulting token as `INSTAGRAM_ACCESS_TOKEN`.
5. **Find Your Instagram Business Account ID:**
   - Query `GET /me/accounts?fields=instagram_business_account` in Graph API Explorer and copy the `instagram_business_account.id` value into `INSTAGRAM_BUSINESS_ACCOUNT_ID`.

---

## 3. X (Twitter) API v2

1. **Register on the X Developer Portal:**
   - Visit [developer.twitter.com](https://developer.twitter.com/) (or `developer.x.com`) and sign up for the **Free** tier.
2. **Create a Project & App:**
   - Open your Project -> App -> **User authentication settings -> Set up**.
   - Set App permissions to **Read and write** (required for `x_post_tweet`, `x_post_thread`, `x_delete_tweet`).
   - Set Type of App to **Web App, Automated App or Bot**, with Callback URI `http://localhost:8000/oauth/x/callback`.
3. **Generate Keys & Tokens:**
   - Go to the **Keys and tokens** tab:
     - Under **Consumer Keys**, copy **API Key** (`X_API_KEY`) and **API Key Secret** (`X_API_SECRET`).
     - Under **Authentication Tokens**, generate **Access Token and Secret** with Read+Write permissions (`X_ACCESS_TOKEN`, `X_ACCESS_TOKEN_SECRET`), plus **Bearer Token** (`X_BEARER_TOKEN`).
     - Under **OAuth 2.0 Client ID and Client Secret**, copy `X_CLIENT_ID` and `X_CLIENT_SECRET` if needed.

---

## 4. Gmail API (Same GCP Project)

1. In your existing **Google Cloud Console** project (`AutoPilot-Agent`), go to **APIs & Services -> Library**, search for **Gmail API**, and click **Enable**.
2. Add the Gmail scope to your OAuth consent screen if prompted.
3. Open [Google OAuth 2.0 Playground](https://developers.google.com/oauthplayground/), enter your GCP OAuth Client ID and Client Secret in the gear menu, and authorize:
   - `https://www.googleapis.com/auth/gmail.send`
   - `https://www.googleapis.com/auth/gmail.compose`
4. Exchange the authorization code for a refresh token and record:
   - `GMAIL_CLIENT_ID`
   - `GMAIL_CLIENT_SECRET`
   - `GMAIL_REFRESH_TOKEN`
   - `GMAIL_SENDER_ADDRESS` (your Gmail address)

---

## 5. Google Calendar API (Same GCP Project)

1. In the same **Google Cloud Console** project, go to **APIs & Services -> Library**, search for **Google Calendar API**, and click **Enable**.
2. In [Google OAuth 2.0 Playground](https://developers.google.com/oauthplayground/), authorize:
   - `https://www.googleapis.com/auth/calendar.events`
3. Exchange the authorization code for a refresh token and record:
   - `GOOGLE_CALENDAR_CLIENT_ID`
   - `GOOGLE_CALENDAR_CLIENT_SECRET`
   - `GOOGLE_CALENDAR_REFRESH_TOKEN`
   - `GOOGLE_CALENDAR_ID=primary`

*(Tip: If you use the same OAuth Client ID for YouTube, Gmail, and Calendar, you can authorize all three scopes together in a single OAuth Playground session and reuse the resulting refresh token.)*

---

## 6. Wiring Everything into `backend/.env`

Copy the template and fill in only the integrations you wish to enable:

```bash
cd backend
cp .env.example .env
```

Example `.env` snippet:

```env
# ── Ollama (local LLM) ─────────────────────────────────────────────────────
OLLAMA_URL=http://127.0.0.1:11434
OLLAMA_MODEL=qwen3.5:4b

# ── YouTube Data API v3 ─────────────────────────────────────────────────────
YOUTUBE_CLIENT_ID=your-gcp-client-id.apps.googleusercontent.com
YOUTUBE_CLIENT_SECRET=your-gcp-client-secret
YOUTUBE_REFRESH_TOKEN=1//0g...

# ── Instagram (Meta Graph API) ──────────────────────────────────────────────
INSTAGRAM_ACCESS_TOKEN=EAAG...
INSTAGRAM_BUSINESS_ACCOUNT_ID=17841400000000000
INSTAGRAM_APP_ID=123456789012345
INSTAGRAM_APP_SECRET=abcdef1234567890

# ── X / Twitter (OAuth 1.0a + OAuth 2.0) ───────────────────────────────────
X_API_KEY=your-consumer-key
X_API_SECRET=your-consumer-secret
X_ACCESS_TOKEN=your-access-token
X_ACCESS_TOKEN_SECRET=your-access-token-secret
X_BEARER_TOKEN=your-bearer-token

# ── Gmail (Google OAuth 2.0) ────────────────────────────────────────────────
GMAIL_CLIENT_ID=your-gcp-client-id.apps.googleusercontent.com
GMAIL_CLIENT_SECRET=your-gcp-client-secret
GMAIL_REFRESH_TOKEN=1//0g...
GMAIL_SENDER_ADDRESS=you@gmail.com

# ── Google Calendar (Google OAuth 2.0) ──────────────────────────────────────
GOOGLE_CALENDAR_CLIENT_ID=your-gcp-client-id.apps.googleusercontent.com
GOOGLE_CALENDAR_CLIENT_SECRET=your-gcp-client-secret
GOOGLE_CALENDAR_REFRESH_TOKEN=1//0g...
GOOGLE_CALENDAR_ID=primary
```

> **Security Note:** Never commit `backend/.env` or `*_credentials.json` files to Git.

---

## 7. Verifying Configuration

1. **Restart the backend** so `python-dotenv` reloads `backend/.env`:
   ```bash
   cd backend
   python run.py
   ```
2. **Check `/api/health`:**
   ```bash
   curl http://127.0.0.1:8000/api/health
   ```
   Verify `"status": "ok"`, `"ollama": true` (if Ollama is running), and `"tools": 48`.
3. **Check `/api/settings` or test a gated endpoint:**
   - Any unconfigured social tool will return `"configured": false` with the exact missing variable names.
   - Once the corresponding variables are populated in `.env`, the tool transitions automatically from key-gated mode to live API execution.
