# OBS Stream Notify v1.3.4

Free, open-source Python script for OBS Studio that announces your live streams on a Facebook Page. Developed by Lukasek5151. Independent project, not affiliated with OBS, Meta, Twitch or YouTube.

## Features
- Automatic Facebook Page posts on stream start, with session-based duplicate protection and a 500 ms fallback state check.
- YouTube and Twitch links, manual or primary OBS service detection.
- Custom message, optional image, test post, publication history.
- Optional end-of-stream update with duration.
- Opens the configured Facebook Page after successful publication.
- Windows DPAPI encrypted local Page token storage; no hosting or subscription required.

## Installation (Windows)
1. Install OBS Studio and a compatible 64-bit Python installation (Python 3.12 was used with OBS 33.0.3 in the original setup).
2. In OBS, open Tools → Scripts → Python Settings and select the Python installation folder.
3. In Scripts, click + and select `OBS_Stream_Notify.py`.
4. Enable **Show advanced settings** in the script. Enter your own YouTube/Twitch URLs, Facebook Page ID and Page Access Token. Click **Save token**.
5. Click **Verify connection (no publication)**, then optionally click **Publish test post** (this creates a real Facebook post). Enable **Automatic stream announcements** when ready.

## Facebook setup
Create your own app at https://developers.facebook.com/apps/ using the Page management use case. In the Graph API Explorer, request `pages_show_list`, `pages_read_engagement`, and `pages_manage_posts` (business-managed Pages may also require `business_management`). Authorize the correct Page, then query `me/accounts?fields=id,name` and `<PAGE_ID>?fields=id,name,access_token` with a valid user token. Paste only the resulting Page token into OBS and save it. Never share credentials or commit them to GitHub. Meta may require additional review or authorization depending on the app and account. This script uses Graph API v27.0 as in the original working build; availability is subject to Meta's API lifecycle.

## Message variables
`{stream_url}`, `{platform}`, `{title}`, `{game}`, `{scene}`. Title and game are manual settings. Automatic mode detects the primary OBS output only; select both manually for multistreaming.

## Limitations
Windows only; English UI. Facebook Pages only, not personal profiles or groups. A token can expire or be revoked. A publication with an ambiguous network error is not retried automatically to avoid duplicate posts. End-of-stream editing depends on the active script session and the returned post ID. The original personal build was reported working by its user; this generalized edition was syntax checked but has not been live-tested with OBS or Meta.

Local data: `%APPDATA%\OBS Stream Notify` (encrypted token and publication history). Do not upload this folder. The script is free; Meta, streaming platforms and OBS have their own terms.

License: MIT.
