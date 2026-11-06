# Technical Design: LinkedIn Creator & Publisher Tool for Project Jini

**Date:** 2026-11-06  
**Status:** Approved for Implementation  
**Target:** Project Jini Desktop Assistant (`download/Jini-Assistant`)  
**Feature:** LinkedIn Post Drafting, Profile Verification, and Direct Publishing via REST API with Spoken Confirmation  

---

## 1. Overview & Objective

The LinkedIn Tool enables Jini to autonomously draft and publish updates to the user's professional LinkedIn network via voice commands in natural Bengali or English.

When summoned, the user can say:
- *"আমার লিঙ্কডইনে একটি পোস্ট লিখো তো যে আমি নতুন একটি পাইথন এআই প্রোজেক্ট বানাচ্ছি।"* (Draft a LinkedIn post for me saying that I am building a new Python AI project.)
- *"এই ড্রাফটটি আমার লিঙ্কডইনে পোস্ট করে দাও।"* (Publish this draft to my LinkedIn.)
- *"আমার লিঙ্কডইন অ্যাকাউন্ট কি কানেক্টেড আছে?"* (Is my LinkedIn account connected?)

Publishing to LinkedIn is a public, reputation-sensitive action. Therefore, it is strictly guarded by Jini's spoken confirmation gate (`CONFIRMED_ACTIONS`), requiring explicit "হ্যাঁ" / "yes" confirmation before any post is transmitted.

---

## 2. Architecture & Data Flow

```
                      +-----------------------------------+
                      |         User Voice / Hotkey       |
                      +-----------------+-----------------+
                                        |
                                        v
                      +-----------------+-----------------+
                      |     Jini Brain (Gemini 3.5 Flash) |
                      +-----------------+-----------------+
                                        |
            (Function Call: tool_draft_linkedin_post / tool_publish_linkedin_post)
                                        |
                                        v
+---------------------------------------+---------------------------------------+
|                        tools/linkedin_tool.py                                 |
|                                                                               |
|  1. Configuration: Reads LINKEDIN_ACCESS_TOKEN & LINKEDIN_PERSON_URN from .env |
|  2. Profile Resolution (OpenID /v2/userinfo):                                 |
|     - Auto-discovers Author URN: urn:li:person:{sub}                          |
|  3. Post Publisher (POST https://api.linkedin.com/rest/posts):               |
|     - Headers: Linkedin-Version: 202601, X-Restli-Protocol-Version: 2.0.0     |
|     - Guarded by Verbal Confirmation Gate ("আকা, আপনি কি নিশ্চিত?")           |
|     - Formats payload: commentary, visibility: "PUBLIC", feedDistribution     |
+---------------------------------------+---------------------------------------+
                                        |
                            (Status / Post URN / URL)
```

---

## 3. Tool Specifications

### 3.1 `tool_draft_linkedin_post(topic: str, tone: str = "professional", language: str = "english") -> dict`
- **Purpose:** Generates a structured LinkedIn post formatted with engaging opening hook, clean line breaks, concise body, and relevant industry hashtags.
- **Returns:**
  ```json
  {
    "done": true,
    "draft": "🚀 Excited to share my latest desktop AI project...\n\n#AI #Python #SoftwareEngineering",
    "topic": "desktop AI assistant",
    "tone": "professional"
  }
  ```

### 3.2 `tool_publish_linkedin_post(content: str, visibility: str = "PUBLIC") -> dict`
- **Purpose:** Transmits the post payload to LinkedIn's REST API.
- **Confirmation:** Requires verbal confirmation ("হ্যাঁ") via Jini's harness before invocation.
- **Headers:**
  - `Authorization: Bearer <LINKEDIN_ACCESS_TOKEN>`
  - `Content-Type: application/json`
  - `X-Restli-Protocol-Version: 2.0.0`
  - `Linkedin-Version: 202601`
- **Endpoint:** `POST https://api.linkedin.com/rest/posts`
- **Returns:**
  ```json
  {
    "done": true,
    "post_urn": "urn:li:share:1234567890",
    "status": "published",
    "note": "Post published successfully to your LinkedIn feed."
  }
  ```

### 3.3 `tool_get_linkedin_status() -> dict`
- **Purpose:** Verifies connection status, profile identity, and token health.
- **Endpoint:** `GET https://api.linkedin.com/v2/userinfo`
- **Returns:**
  ```json
  {
    "connected": true,
    "name": "Asif Rabetul",
    "urn": "urn:li:person:abcdef123",
    "email": "user@example.com"
  }
  ```

---

## 4. Setup & Onboarding (`tools/setup_linkedin.py`)

A guided wizard for the user:
1. Explains how to create a LinkedIn Developer App with `w_member_social` and `openid, profile` scopes.
2. Prompts the user to enter their Access Token.
3. Automatically connects to `https://api.linkedin.com/v2/userinfo` to verify the token and obtain the `sub` (Author URN).
4. Appends `LINKEDIN_ACCESS_TOKEN` and `LINKEDIN_PERSON_URN` into `.env`.
5. Performs a dry verification test.

---

## 5. Security & Safety

1. **Token Protection:** `LINKEDIN_ACCESS_TOKEN` is loaded strictly from `.env` and never logged or exposed.
2. **Confirmation Gate:** `publish_linkedin_post` and `tool_publish_linkedin_post` are registered in `CONFIRMED_ACTIONS`. Jini will always pause and demand a spoken "হ্যাঁ" before posting.
3. **Graceful Fallbacks:** If the token is missing, expired, or invalid, Jini reports the condition courteously in Bengali without crashing.
