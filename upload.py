"""Upload final.mp4 as PRIVATE to YouTube (resumable) and the review copy to Drive.
Never publishes unless AUTO_PUBLISH=true AND the story has approved_for_public=true.
Secrets (env, from GitHub secrets): YT_CLIENT_ID, YT_CLIENT_SECRET, YT_REFRESH_TOKEN,
DRIVE_REFRESH_TOKEN (same client)."""
import os, json, sys
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from common import OUT, next_story

TOKEN_URI = "https://oauth2.googleapis.com/token"


def creds(refresh):
    return Credentials(None, refresh_token=refresh, token_uri=TOKEN_URI,
                       client_id=os.environ["YT_CLIENT_ID"], client_secret=os.environ["YT_CLIENT_SECRET"])


s = next_story()
publish = os.environ.get("AUTO_PUBLISH") == "true" and s.get("approved_for_public") is True
vid, privacy = None, None
if os.environ.get("YT_UPLOAD") == "true":  # only with an explicit go from Majed
    import glob
    for pf in glob.glob("assets/_generated_provenance.json") + glob.glob("assets/*provenance*.json"):
        if "user-provided" in open(pf).read() or os.path.exists("assets/cta_green.mp4"):
            sys.exit("REFUSED: build contains a user-provided (publication-unverified) asset; YouTube upload blocked")
    rp = OUT / "ypp_report.json"
    if not rp.exists() or not json.loads(rp.read_text()).get("passed") or json.loads(rp.read_text()).get("story_id") != s["id"]:
        sys.exit("REFUSED: YPP pre-upload compliance report missing or failed for this story")
    yt = build("youtube", "v3", credentials=creds(os.environ["YT_REFRESH_TOKEN"]))
    body = {"snippet": {"title": s["title"], "description": s["description"], "tags": s.get("tags", []),
                        "categoryId": "24", "defaultLanguage": "ar"},
            "status": {"privacyStatus": "public" if publish else "private", "selfDeclaredMadeForKids": False}}
    req = yt.videos().insert(part="snippet,status", body=body,
                             media_body=MediaFileUpload(str(OUT / "final.mp4"), chunksize=-1, resumable=True))
    resp = None
    while resp is None:
        _, resp = req.next_chunk()
    vid = resp["id"]
    if (OUT / "thumb.jpg").exists():
        yt.thumbnails().set(videoId=vid, media_body=MediaFileUpload(str(OUT / "thumb.jpg"))).execute()
    privacy = body["status"]["privacyStatus"]
drive = build("drive", "v3", credentials=creds(os.environ["DRIVE_REFRESH_TOKEN"]))
# drive.file scope: the app can only use folders it created, so find-or-create one.
q = "name='MN Daily Review' and mimeType='application/vnd.google-apps.folder' and trashed=false"
found = drive.files().list(q=q, fields="files(id)").execute().get("files", [])
folder = found[0]["id"] if found else drive.files().create(
    body={"name": "MN Daily Review", "mimeType": "application/vnd.google-apps.folder"}, fields="id").execute()["id"]
for fn in ("final.mp4", "preview.mp4"):
    if (OUT / fn).exists():
        fid = drive.files().create(body={"name": f"{s['id']}{os.environ.get('REVIEW_SUFFIX', '')}_{fn}", "parents": [folder]},
                                   media_body=MediaFileUpload(str(OUT / fn), resumable=True), fields="id").execute()["id"]
        share = os.environ.get("REVIEW_SHARE_WITH")  # Majed's own other account, so the preview can be fetched
        if share:
            drive.permissions().create(fileId=fid, body={"type": "user", "role": "reader", "emailAddress": share},
                                       sendNotificationEmail=False).execute()
print(json.dumps({"video_id": vid, "privacy": privacy, "drive_folder": folder}))
