import requests
from send_to_chemspeed import get_token

API_BASE_URL = "http://10.73.58.47/"
TOKEN = get_token(API_BASE_URL)
print("Token received")

def get_latest_run_results():
    url = f"{API_BASE_URL}cst-api/v1/production/experimentation/run/get-run-state"
    headers = {
        "Authorization": f"Bearer {TOKEN}",
        "accept": "application/json",
        "Content-Type": "application/json"
    }
    payload = {
        "IncludeDocuments": False,
        "RunIds": []  # Empty means fetch all runs
    }

    response = requests.post(url, json=payload, headers=headers)
    response.raise_for_status()

    runs = response.json().get("result", [])
    if not runs:
        print("No run results found.")
        return

    last_run = max(runs, key=lambda x: x["RunId"])
    print(f"Last Run ID: {last_run['RunId']}")
    print(f"Label: {last_run.get('RunLabel')}")
    return last_run

if __name__ == "__main__":
    get_latest_run_results()