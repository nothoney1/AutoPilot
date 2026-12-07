"""Social-media posting tools: YouTube, Instagram, X (Twitter).

Each tool checks for required environment variables before attempting any
API call. If a variable is missing it returns a helpful configuration dict
instead of raising an exception.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Dict, List

from app.tools.base import BaseTool, ToolExecutionError, ToolValidationError


# ---------------------------------------------------------------------------
# Shared helpers
# ---------------------------------------------------------------------------

def _env(*names: str) -> Dict[str, str | None]:
    return {n: os.getenv(n) for n in names}


def _missing(env_map: Dict[str, str | None]) -> List[str]:
    return [k for k, v in env_map.items() if not v]


def _not_configured(tool_name: str, required_vars: List[str]) -> Dict[str, Any]:
    return {
        "configured": False,
        "tool": tool_name,
        "message": (
            f"{tool_name} requires these environment variables to be set: "
            + ", ".join(required_vars)
        ),
        "required_env_vars": required_vars,
    }


def _google_credentials(client_id: str, client_secret: str, refresh_token: str):
    """Build a google.oauth2.credentials.Credentials object from env vars."""
    try:
        from google.oauth2.credentials import Credentials
    except ImportError as exc:
        raise ToolExecutionError(
            f"google-auth is not installed: {exc}. "
            "Run: pip install google-auth google-api-python-client"
        )
    return Credentials(
        token=None,
        refresh_token=refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=client_id,
        client_secret=client_secret,
    )


# ---------------------------------------------------------------------------
# YouTube
# ---------------------------------------------------------------------------

_YT_VARS = ["YOUTUBE_CLIENT_ID", "YOUTUBE_CLIENT_SECRET", "YOUTUBE_REFRESH_TOKEN"]


class YouTubeUploadTool(BaseTool):
    name = "youtube_upload_video"
    description = (
        "Upload a local video file to YouTube using the Data API v3. "
        "Requires YOUTUBE_CLIENT_ID, YOUTUBE_CLIENT_SECRET, YOUTUBE_REFRESH_TOKEN."
    )
    primary_intents = ["youtube", "upload", "social"]
    secondary_intents = ["video", "content"]
    required_inputs = ["file_path", "title"]
    parameters = {
        "file_path": {
            "type": "string",
            "description": "Local path to the video file.",
        },
        "title": {"type": "string", "description": "Video title."},
        "description": {"type": "string", "description": "Video description."},
        "tags": {
            "type": "array",
            "description": "List of tag strings.",
        },
        "privacy": {
            "type": "string",
            "description": "public | unlisted | private (default private).",
        },
        "category_id": {
            "type": "string",
            "description": "YouTube category ID (default '22' = People & Blogs).",
        },
    }

    def execute(self, payload: Dict[str, Any] | None = None) -> Dict[str, Any]:
        payload = payload or {}
        env = _env(*_YT_VARS)
        missing = _missing(env)
        if missing:
            return _not_configured(self.name, missing)

        file_path = str(payload.get("file_path") or "").strip()
        if not file_path:
            raise ToolValidationError("file_path is required.")
        if not Path(file_path).exists():
            raise ToolExecutionError(f"Video file not found: {file_path}")
        title = str(payload.get("title") or "").strip()
        if not title:
            raise ToolValidationError("title is required.")

        try:
            from googleapiclient.discovery import build
            from googleapiclient.http import MediaFileUpload
        except ImportError as exc:
            raise ToolExecutionError(
                f"google-api-python-client is not installed: {exc}"
            )

        creds = _google_credentials(
            env["YOUTUBE_CLIENT_ID"],
            env["YOUTUBE_CLIENT_SECRET"],
            env["YOUTUBE_REFRESH_TOKEN"],
        )
        try:
            youtube = build("youtube", "v3", credentials=creds)
        except Exception as exc:
            raise ToolExecutionError(f"Cannot build YouTube client: {exc}")

        tags = payload.get("tags") or []
        if isinstance(tags, str):
            try:
                tags = json.loads(tags)
            except Exception:
                tags = [t.strip() for t in tags.split(",") if t.strip()]

        body = {
            "snippet": {
                "title": title,
                "description": str(payload.get("description") or ""),
                "tags": tags,
                "categoryId": str(payload.get("category_id") or "22"),
            },
            "status": {
                "privacyStatus": str(payload.get("privacy") or "private"),
            },
        }
        media = MediaFileUpload(
            file_path,
            resumable=True,
            chunksize=1024 * 1024 * 5,
        )
        try:
            request = youtube.videos().insert(
                part="snippet,status",
                body=body,
                media_body=media,
            )
            response = None
            while response is None:
                _status, response = request.next_chunk()
        except Exception as exc:
            raise ToolExecutionError(f"YouTube upload failed: {exc}")

        video_id = response.get("id", "")
        return {
            "success": True,
            "video_id": video_id,
            "url": f"https://www.youtube.com/watch?v={video_id}",
            "title": title,
            "privacy": body["status"]["privacyStatus"],
        }


class YouTubePostTool(BaseTool):
    name = "youtube_create_post"
    description = (
        "Create a YouTube Community post. "
        "Requires YOUTUBE_CLIENT_ID, YOUTUBE_CLIENT_SECRET, YOUTUBE_REFRESH_TOKEN."
    )
    primary_intents = ["youtube", "social", "post"]
    secondary_intents = ["community", "content"]
    required_inputs = ["text"]
    parameters = {
        "text": {"type": "string", "description": "Post text content."},
        "image_url": {
            "type": "string",
            "description": "Optional image URL to attach.",
        },
    }

    def execute(self, payload: Dict[str, Any] | None = None) -> Dict[str, Any]:
        payload = payload or {}
        env = _env(*_YT_VARS)
        missing = _missing(env)
        if missing:
            return _not_configured(self.name, missing)

        text = str(payload.get("text") or "").strip()
        if not text:
            raise ToolValidationError("text is required.")

        try:
            from googleapiclient.discovery import build
        except ImportError as exc:
            raise ToolExecutionError(f"google-api-python-client not installed: {exc}")

        creds = _google_credentials(
            env["YOUTUBE_CLIENT_ID"],
            env["YOUTUBE_CLIENT_SECRET"],
            env["YOUTUBE_REFRESH_TOKEN"],
        )
        try:
            youtube = build("youtube", "v3", credentials=creds)
            body: Dict[str, Any] = {
                "snippet": {
                    "textOriginal": text,
                }
            }
            response = (
                youtube.communityPosts()  # type: ignore[attr-defined]
                .insert(part="snippet", body=body)
                .execute()
            )
        except Exception as exc:
            raise ToolExecutionError(f"Community post failed: {exc}")

        return {
            "success": True,
            "post_id": response.get("id", ""),
            "text": text[:200],
        }


# ---------------------------------------------------------------------------
# Instagram
# ---------------------------------------------------------------------------

_IG_VARS = ["INSTAGRAM_ACCESS_TOKEN", "INSTAGRAM_BUSINESS_ID"]
_IG_API = "https://graph.facebook.com/v19.0"


def _ig_post(endpoint: str, params: Dict[str, Any]) -> Dict[str, Any]:
    try:
        import requests
    except ImportError as exc:
        raise ToolExecutionError(f"requests is not installed: {exc}")
    resp = requests.post(endpoint, json=params, timeout=60)
    try:
        data = resp.json()
    except Exception:
        data = {"raw": resp.text}
    if not resp.ok:
        raise ToolExecutionError(
            f"Instagram API error {resp.status_code}: {data}"
        )
    return data


class InstagramPostMediaTool(BaseTool):
    name = "instagram_post_media"
    description = (
        "Upload an image or video to an Instagram Business account using "
        "the Graph API. "
        "Requires INSTAGRAM_ACCESS_TOKEN and INSTAGRAM_BUSINESS_ID."
    )
    primary_intents = ["instagram", "social", "post"]
    secondary_intents = ["media", "content"]
    required_inputs = ["media_url", "caption"]
    parameters = {
        "media_url": {
            "type": "string",
            "description": "Public URL of the image or video.",
        },
        "caption": {"type": "string", "description": "Post caption."},
        "media_type": {
            "type": "string",
            "description": "IMAGE or VIDEO (default IMAGE).",
        },
    }

    def execute(self, payload: Dict[str, Any] | None = None) -> Dict[str, Any]:
        payload = payload or {}
        env = _env(*_IG_VARS)
        missing = _missing(env)
        if missing:
            return _not_configured(self.name, missing)

        media_url = str(payload.get("media_url") or "").strip()
        caption = str(payload.get("caption") or "").strip()
        if not media_url:
            raise ToolValidationError("media_url is required.")
        if not caption:
            raise ToolValidationError("caption is required.")
        media_type = str(payload.get("media_type") or "IMAGE").upper()
        ig_id = env["INSTAGRAM_BUSINESS_ID"]
        token = env["INSTAGRAM_ACCESS_TOKEN"]

        # Step 1: create container
        container_params: Dict[str, Any] = {
            "caption": caption,
            "access_token": token,
        }
        if media_type == "VIDEO":
            container_params["video_url"] = media_url
            container_params["media_type"] = "VIDEO"
        else:
            container_params["image_url"] = media_url

        container = _ig_post(f"{_IG_API}/{ig_id}/media", container_params)
        container_id = container.get("id")
        if not container_id:
            raise ToolExecutionError(f"No container id in response: {container}")

        # Step 2: publish
        publish = _ig_post(
            f"{_IG_API}/{ig_id}/media_publish",
            {"creation_id": container_id, "access_token": token},
        )
        return {
            "success": True,
            "media_id": publish.get("id", ""),
            "container_id": container_id,
            "media_type": media_type,
        }


class InstagramPostReelTool(BaseTool):
    name = "instagram_post_reel"
    description = (
        "Upload a video as an Instagram Reel. "
        "Requires INSTAGRAM_ACCESS_TOKEN and INSTAGRAM_BUSINESS_ID."
    )
    primary_intents = ["instagram", "social", "reel"]
    secondary_intents = ["video", "content"]
    required_inputs = ["video_url", "caption"]
    parameters = {
        "video_url": {
            "type": "string",
            "description": "Public URL of the video.",
        },
        "caption": {"type": "string", "description": "Reel caption."},
        "share_to_feed": {
            "type": "boolean",
            "description": "Also share to main feed (default true).",
        },
    }

    def execute(self, payload: Dict[str, Any] | None = None) -> Dict[str, Any]:
        payload = payload or {}
        env = _env(*_IG_VARS)
        missing = _missing(env)
        if missing:
            return _not_configured(self.name, missing)

        video_url = str(payload.get("video_url") or "").strip()
        caption = str(payload.get("caption") or "").strip()
        if not video_url:
            raise ToolValidationError("video_url is required.")
        ig_id = env["INSTAGRAM_BUSINESS_ID"]
        token = env["INSTAGRAM_ACCESS_TOKEN"]

        container_params = {
            "media_type": "REELS",
            "video_url": video_url,
            "caption": caption,
            "share_to_feed": str(payload.get("share_to_feed", True)).lower(),
            "access_token": token,
        }
        container = _ig_post(f"{_IG_API}/{ig_id}/media", container_params)
        container_id = container.get("id")
        if not container_id:
            raise ToolExecutionError(f"No container id: {container}")

        publish = _ig_post(
            f"{_IG_API}/{ig_id}/media_publish",
            {"creation_id": container_id, "access_token": token},
        )
        return {
            "success": True,
            "reel_id": publish.get("id", ""),
            "container_id": container_id,
        }


class InstagramStoryTool(BaseTool):
    name = "instagram_story"
    description = (
        "Post an image or video as an Instagram Story. "
        "Requires INSTAGRAM_ACCESS_TOKEN and INSTAGRAM_BUSINESS_ID."
    )
    primary_intents = ["instagram", "social", "story"]
    secondary_intents = ["media", "content"]
    required_inputs = ["media_url"]
    parameters = {
        "media_url": {
            "type": "string",
            "description": "Public URL of the image or video.",
        },
        "media_type": {
            "type": "string",
            "description": "IMAGE or VIDEO (default IMAGE).",
        },
    }

    def execute(self, payload: Dict[str, Any] | None = None) -> Dict[str, Any]:
        payload = payload or {}
        env = _env(*_IG_VARS)
        missing = _missing(env)
        if missing:
            return _not_configured(self.name, missing)

        media_url = str(payload.get("media_url") or "").strip()
        if not media_url:
            raise ToolValidationError("media_url is required.")
        media_type = str(payload.get("media_type") or "IMAGE").upper()
        ig_id = env["INSTAGRAM_BUSINESS_ID"]
        token = env["INSTAGRAM_ACCESS_TOKEN"]

        container_params: Dict[str, Any] = {
            "media_type": "STORIES",
            "access_token": token,
        }
        if media_type == "VIDEO":
            container_params["video_url"] = media_url
        else:
            container_params["image_url"] = media_url

        container = _ig_post(f"{_IG_API}/{ig_id}/media", container_params)
        container_id = container.get("id")
        if not container_id:
            raise ToolExecutionError(f"No container id: {container}")

        publish = _ig_post(
            f"{_IG_API}/{ig_id}/media_publish",
            {"creation_id": container_id, "access_token": token},
        )
        return {
            "success": True,
            "story_id": publish.get("id", ""),
            "container_id": container_id,
            "media_type": media_type,
        }


# ---------------------------------------------------------------------------
# X (Twitter)
# ---------------------------------------------------------------------------

_X_VARS = ["X_API_KEY", "X_API_SECRET", "X_ACCESS_TOKEN", "X_ACCESS_SECRET"]


def _tweepy_client(env: Dict[str, str | None]):
    try:
        import tweepy
    except ImportError as exc:
        raise ToolExecutionError(f"tweepy is not installed: {exc}")
    return tweepy.Client(
        consumer_key=env["X_API_KEY"],
        consumer_secret=env["X_API_SECRET"],
        access_token=env["X_ACCESS_TOKEN"],
        access_token_secret=env["X_ACCESS_SECRET"],
    )


class XPostTweetTool(BaseTool):
    name = "x_post_tweet"
    description = (
        "Post a tweet using the X (Twitter) API v2. "
        "Requires X_API_KEY, X_API_SECRET, X_ACCESS_TOKEN, X_ACCESS_SECRET."
    )
    primary_intents = ["twitter", "x", "social", "tweet"]
    secondary_intents = ["post", "content"]
    required_inputs = ["text"]
    parameters = {
        "text": {"type": "string", "description": "Tweet text (max 280 chars)."},
        "reply_to_id": {
            "type": "string",
            "description": "Tweet ID to reply to (optional).",
        },
    }

    def execute(self, payload: Dict[str, Any] | None = None) -> Dict[str, Any]:
        payload = payload or {}
        env = _env(*_X_VARS)
        missing = _missing(env)
        if missing:
            return _not_configured(self.name, missing)

        text = str(payload.get("text") or "").strip()
        if not text:
            raise ToolValidationError("text is required.")
        if len(text) > 280:
            raise ToolValidationError("Tweet text exceeds 280 characters.")

        client = _tweepy_client(env)
        kwargs: Dict[str, Any] = {"text": text}
        reply_to = payload.get("reply_to_id")
        if reply_to:
            kwargs["in_reply_to_tweet_id"] = str(reply_to)

        try:
            response = client.create_tweet(**kwargs)
        except Exception as exc:
            raise ToolExecutionError(f"Tweet failed: {exc}")

        tweet_id = str(response.data["id"]) if response.data else ""
        return {
            "success": True,
            "tweet_id": tweet_id,
            "url": f"https://x.com/i/web/status/{tweet_id}",
            "text": text[:280],
        }


class XPostThreadTool(BaseTool):
    name = "x_post_thread"
    description = (
        "Post a series of tweets as a thread on X (Twitter). "
        "Requires X_API_KEY, X_API_SECRET, X_ACCESS_TOKEN, X_ACCESS_SECRET."
    )
    primary_intents = ["twitter", "x", "social", "thread"]
    secondary_intents = ["post", "content"]
    required_inputs = ["tweets"]
    parameters = {
        "tweets": {
            "type": "array",
            "description": "List of tweet text strings (each max 280 chars).",
        },
    }

    def execute(self, payload: Dict[str, Any] | None = None) -> Dict[str, Any]:
        payload = payload or {}
        env = _env(*_X_VARS)
        missing = _missing(env)
        if missing:
            return _not_configured(self.name, missing)

        raw_tweets = payload.get("tweets") or []
        if isinstance(raw_tweets, str):
            try:
                raw_tweets = json.loads(raw_tweets)
            except Exception:
                raw_tweets = [raw_tweets]
        if not raw_tweets:
            raise ToolValidationError("tweets list is required and must not be empty.")

        tweets = [str(t)[:280] for t in raw_tweets if str(t).strip()]
        client = _tweepy_client(env)

        posted: List[Dict[str, str]] = []
        reply_to: str | None = None
        try:
            for text in tweets:
                kwargs: Dict[str, Any] = {"text": text}
                if reply_to:
                    kwargs["in_reply_to_tweet_id"] = reply_to
                resp = client.create_tweet(**kwargs)
                tweet_id = str(resp.data["id"]) if resp.data else ""
                posted.append({
                    "tweet_id": tweet_id,
                    "url": f"https://x.com/i/web/status/{tweet_id}",
                    "text": text,
                })
                reply_to = tweet_id
        except Exception as exc:
            raise ToolExecutionError(
                f"Thread failed at tweet {len(posted) + 1}: {exc}"
            )

        return {
            "success": True,
            "tweet_count": len(posted),
            "tweets": posted,
        }


class XDeleteTweetTool(BaseTool):
    name = "x_delete_tweet"
    description = (
        "Delete a tweet by its ID. "
        "Requires X_API_KEY, X_API_SECRET, X_ACCESS_TOKEN, X_ACCESS_SECRET."
    )
    primary_intents = ["twitter", "x", "social", "delete"]
    secondary_intents = ["moderation"]
    required_inputs = ["tweet_id"]
    parameters = {
        "tweet_id": {"type": "string", "description": "ID of the tweet to delete."},
    }

    def execute(self, payload: Dict[str, Any] | None = None) -> Dict[str, Any]:
        payload = payload or {}
        env = _env(*_X_VARS)
        missing = _missing(env)
        if missing:
            return _not_configured(self.name, missing)

        tweet_id = str(payload.get("tweet_id") or "").strip()
        if not tweet_id:
            raise ToolValidationError("tweet_id is required.")

        client = _tweepy_client(env)
        try:
            response = client.delete_tweet(tweet_id)
        except Exception as exc:
            raise ToolExecutionError(f"Delete failed: {exc}")

        deleted = response.data.get("deleted", False) if response.data else False
        return {"success": deleted, "tweet_id": tweet_id}


TOOLS = [
    YouTubeUploadTool,
    YouTubePostTool,
    InstagramPostMediaTool,
    InstagramPostReelTool,
    InstagramStoryTool,
    XPostTweetTool,
    XPostThreadTool,
    XDeleteTweetTool,
]
