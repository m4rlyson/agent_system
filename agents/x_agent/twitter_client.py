"""
twitter_client.py — Thin tweepy wrapper for XAgent.

Responsibilities:
  - OAuth 1.0a client for posting (write operations)
  - Bearer Token client for reading (future use)
  - Post single tweet
  - Post a thread (native reply chain)
  - No business logic — pure API adapter

Credentials expected in environment:
  X_API_KEY, X_API_SECRET, X_ACCESS_TOKEN, X_ACCESS_TOKEN_SECRET
  X_BEARER_TOKEN (optional — for read operations)
"""

import os
import logging
from dataclasses import dataclass
from typing import Optional
from urllib.parse import unquote

import tweepy

logger = logging.getLogger(__name__)


class TwitterClientError(Exception):
    """Raised when the X API returns an error or credentials are missing."""


@dataclass
class TweetResult:
    tweet_id: str
    text: str


class TwitterClient:
    """
    Thin wrapper around tweepy.Client (v2) + tweepy.API (v1.1 for media upload).

    Three clients created lazily:
      _write_client — tweepy.Client OAuth 1.0a, for create_tweet (v2)
      _read_client  — tweepy.Client Bearer Token, for future read ops
      _media_api    — tweepy.API OAuth 1.0a, for media_upload (v1.1 only)

    Lazy init means the bot starts cleanly even without .env credentials.
    """

    def __init__(self):
        self._write_client: Optional[tweepy.Client] = None
        self._read_client:  Optional[tweepy.Client] = None
        self._media_api:    Optional[tweepy.API]    = None

    # ── Client factories ──────────────────────────────────────────────────────

    def _get_write_client(self) -> tweepy.Client:
        if self._write_client is not None:
            return self._write_client

        api_key       = os.environ.get("X_API_KEY")
        api_secret    = os.environ.get("X_API_SECRET")
        access_token  = os.environ.get("X_ACCESS_TOKEN")
        access_secret = os.environ.get("X_ACCESS_TOKEN_SECRET")

        missing = [
            k for k, v in {
                "X_API_KEY":              api_key,
                "X_API_SECRET":           api_secret,
                "X_ACCESS_TOKEN":         access_token,
                "X_ACCESS_TOKEN_SECRET":  access_secret,
            }.items() if not v
        ]
        if missing:
            raise TwitterClientError(
                f"Missing X credentials in .env: {', '.join(missing)}"
            )

        self._write_client = tweepy.Client(
            consumer_key        = api_key,
            consumer_secret     = api_secret,
            access_token        = access_token,
            access_token_secret = access_secret,
        )
        logger.info("[twitter_client] OAuth 1.0a write client initialized")
        return self._write_client

    def _get_read_client(self) -> tweepy.Client:
        """
        Return a Bearer Token read client.
        NOTE: X Free/Basic developer tier restricts most read endpoints.
        The agent uses OAuth 1.0a for all write operations — this client
        is reserved for future read use if the plan supports it.
        """
        if self._read_client is not None:
            return self._read_client

        bearer_token = os.environ.get("X_BEARER_TOKEN")
        if not bearer_token:
            raise TwitterClientError(
                "X_BEARER_TOKEN not set in .env. Required for read operations."
            )
        # URL-decode in case the token was pasted with %2B or similar encoding
        bearer_token = unquote(bearer_token)

        self._read_client = tweepy.Client(bearer_token=bearer_token)
        logger.info("[twitter_client] Bearer Token read client initialized")
        return self._read_client

    def _get_media_api(self) -> tweepy.API:
        """
        Return a tweepy.API (v1.1) client for media_upload.
        Media upload is only available on v1.1 — tweepy.Client (v2) does not
        support it. Same OAuth 1.0a credentials as the write client.
        """
        if self._media_api is not None:
            return self._media_api

        api_key       = os.environ.get("X_API_KEY")
        api_secret    = os.environ.get("X_API_SECRET")
        access_token  = os.environ.get("X_ACCESS_TOKEN")
        access_secret = os.environ.get("X_ACCESS_TOKEN_SECRET")

        missing = [
            k for k, v in {
                "X_API_KEY":             api_key,
                "X_API_SECRET":          api_secret,
                "X_ACCESS_TOKEN":        access_token,
                "X_ACCESS_TOKEN_SECRET": access_secret,
            }.items() if not v
        ]
        if missing:
            raise TwitterClientError(
                f"Missing X credentials for media upload: {', '.join(missing)}"
            )

        auth = tweepy.OAuth1UserHandler(
            consumer_key        = api_key,
            consumer_secret     = api_secret,
            access_token        = access_token,
            access_token_secret = access_secret,
        )
        self._media_api = tweepy.API(auth)
        logger.info("[twitter_client] OAuth 1.0a media API (v1.1) initialized")
        return self._media_api

    def _upload_media(self, image_path: str) -> str:
        """
        Upload an image via the v1.1 media upload endpoint.
        Returns the media_id string to attach to a tweet.
        Raises TwitterClientError on failure.
        """
        api = self._get_media_api()
        try:
            media = api.media_upload(filename=image_path)
            media_id = str(media.media_id)
            logger.info(f"[twitter_client] Media uploaded — id={media_id}")
            return media_id
        except tweepy.TweepyException as e:
            raise TwitterClientError(f"Media upload failed: {e}") from e

    # ── Public API ────────────────────────────────────────────────────────────

    def post_tweet(self, text: str) -> TweetResult:
        """
        Post a single tweet.
        Returns TweetResult with tweet_id and text.
        Raises TwitterClientError on any API failure.
        """
        client = self._get_write_client()
        try:
            response = client.create_tweet(text=text)
            tweet_id = str(response.data["id"])
            logger.info(f"[twitter_client] Posted tweet {tweet_id}")
            return TweetResult(tweet_id=tweet_id, text=text)
        except tweepy.TweepyException as e:
            raise TwitterClientError(f"Failed to post tweet: {e}") from e

    def post_tweet_with_media(self, text: str, image_path: str) -> TweetResult:
        """
        Upload image and post a tweet with it attached.
        Falls back to text-only if media upload fails (logs warning).
        """
        try:
            media_id = self._upload_media(image_path)
        except TwitterClientError as e:
            logger.warning(f"[twitter_client] Media upload failed, posting text-only: {e}")
            return self.post_tweet(text)

        client = self._get_write_client()
        try:
            response = client.create_tweet(text=text, media_ids=[media_id])
            tweet_id = str(response.data["id"])
            logger.info(f"[twitter_client] Posted tweet with media {tweet_id}")
            return TweetResult(tweet_id=tweet_id, text=text)
        except tweepy.TweepyException as e:
            raise TwitterClientError(f"Failed to post tweet with media: {e}") from e

    def post_reply_with_media(
        self, text: str, reply_to_id: str, image_path: str
    ) -> TweetResult:
        """
        Upload image and post a reply with it attached.
        Falls back to plain reply if media upload fails.
        """
        try:
            media_id = self._upload_media(image_path)
        except TwitterClientError as e:
            logger.warning(f"[twitter_client] Media upload failed, posting reply text-only: {e}")
            return self.post_reply(text, reply_to_id)

        client = self._get_write_client()
        try:
            response = client.create_tweet(
                text=text,
                in_reply_to_tweet_id=reply_to_id,
                media_ids=[media_id],
            )
            tweet_id = str(response.data["id"])
            logger.info(f"[twitter_client] Posted reply with media {tweet_id} → {reply_to_id}")
            return TweetResult(tweet_id=tweet_id, text=text)
        except tweepy.TweepyException as e:
            raise TwitterClientError(
                f"Failed to post reply with media to {reply_to_id}: {e}"
            ) from e

    def post_reply(self, text: str, reply_to_id: str) -> TweetResult:
        """
        Post a reply to an existing tweet (used for thread construction).
        reply_to_id — tweet_id of the parent tweet.
        Raises TwitterClientError on any API failure.
        """
        client = self._get_write_client()
        try:
            response = client.create_tweet(
                text=text,
                in_reply_to_tweet_id=reply_to_id,
            )
            tweet_id = str(response.data["id"])
            logger.info(f"[twitter_client] Posted reply {tweet_id} → {reply_to_id}")
            return TweetResult(tweet_id=tweet_id, text=text)
        except tweepy.TweepyException as e:
            raise TwitterClientError(
                f"Failed to post reply to {reply_to_id}: {e}"
            ) from e

    def post_thread(self, parts: list) -> list:
        """
        Post a list of tweet texts as a native X reply chain (thread).

        parts   — ordered list of tweet text strings (each ≤ 280 chars).
                  Caller is responsible for length enforcement.

        Returns a list of TweetResult in posting order.
        The first item is the root tweet.
        Raises TwitterClientError on any API failure (partial thread possible).
        """
        if not parts:
            raise TwitterClientError("post_thread called with empty parts list")

        results: list = []

        # Post root tweet
        root = self.post_tweet(parts[0])
        results.append(root)

        # Post each subsequent part as a reply to the previous
        prev_id = root.tweet_id
        for part_text in parts[1:]:
            reply = self.post_reply(part_text, reply_to_id=prev_id)
            results.append(reply)
            prev_id = reply.tweet_id

        logger.info(
            f"[twitter_client] Thread posted: {len(results)} tweets, "
            f"root={results[0].tweet_id}"
        )
        return results
