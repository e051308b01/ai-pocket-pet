import os
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]
BASE_DIR = os.path.dirname(os.path.abspath(__file__))
CRED_PATH = os.path.join(BASE_DIR, "credentials.json")
TOKEN_PATH = os.path.join(BASE_DIR, "token.json")


def get_gmail_service():
    creds = None
    if os.path.exists(TOKEN_PATH):
        creds = Credentials.from_authorized_user_file(TOKEN_PATH, SCOPES)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not os.path.exists(CRED_PATH):
                raise FileNotFoundError("找不到 credentials.json，請確認已從 Google Cloud Console 下載 OAuth 桌面版憑證。")
            flow = InstalledAppFlow.from_client_secrets_file(CRED_PATH, SCOPES)
            creds = flow.run_local_server(port=0)
        with open(TOKEN_PATH, "w", encoding="utf-8") as token_file:
            token_file.write(creds.to_json())
    return build("gmail", "v1", credentials=creds)


def fetch_unread_emails(max_results: int = 5):
    service = get_gmail_service()
    res = service.users().messages().list(
        userId="me", q="is:unread in:inbox", maxResults=max_results
    ).execute()
    messages = res.get("messages", [])
    results = []
    for item in messages:
        msg = service.users().messages().get(
            userId="me",
            id=item["id"],
            format="metadata",
            metadataHeaders=["From", "Subject", "Date"]
        ).execute()
        headers = {h["name"]: h["value"] for h in msg.get("payload", {}).get("headers", [])}
        results.append({
            "from": headers.get("From", "未知寄件者"),
            "subject": headers.get("Subject", "(無主旨)"),
            "date": headers.get("Date", ""),
            "snippet": msg.get("snippet", "")
        })
    return results


if __name__ == "__main__":
    mails = fetch_unread_emails(5)
    print(f"授權成功！目前收件匣未讀信件共 {len(mails)} 封（顯示前 5 封）：")
    for idx, m in enumerate(mails, 1):
        print(f"{idx}. {m['subject']} — {m['from']}")
