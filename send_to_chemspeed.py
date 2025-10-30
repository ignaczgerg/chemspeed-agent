import requests
import pandas as pd
import json
import os
from datetime import datetime
from run import NpEncoder
import logging
import sqlite3

DB_PATH = "chemspeed.db"
API_BASE_URL = "http://10.73.58.47/"
CREDENTIALS = {"username": "PublicApi", "password": "S1cr2t"}
ALLOWED_TABLES = {"reactions", "multi_reactions"}


def get_token(base_URL):
    """
    This function log into the server and generate a token for API Call.

    Parameters:
    - base_URL (str): The server url.

    Returns:
    - token: A string that will be need for all API request.
    """

    URL = base_URL + "cst-api/v1/infrastructure/authorization/login"

    headers = {"accept": "application/json", "Content-Type": "application/json"}

    Credentials = {
        "Credentials": {
            "Username": CREDENTIALS['username'],
            "Password": CREDENTIALS['password'],
        }
    }

    resp = requests.post(URL, headers=headers, json=Credentials)

    j = resp.json()
    token = j["authorizationContext"]["accessToken"]

    if resp.status_code != 200:
        print("error: " + str(resp.status_code))
    else:

        print("Authorization was successful")

    return token

def get_ready_reactions(n, table) -> pd.DataFrame | None: 
    """
    Get the top n reactions marked as 'Ready' in the reactions table.
    Update their status to 'WithChemspeed' after retrieval.
    """
    if table not in ALLOWED_TABLES:
        raise ValueError(f"Unknown table {table!r}; allowed: {sorted(ALLOWED_TABLES)}")

    print("Fetching top reactions from the db...")
    conn = sqlite3.connect(DB_PATH, timeout=5.0)
    cursor = conn.cursor()

    try:
        df = pd.read_sql_query(f"""
            SELECT *
            FROM {table}
            WHERE Status = 'Ready'
            ORDER BY UCB_score DESC
            LIMIT ?
        """, conn, params=(n,))

        if not df.empty:
            reaction_ids = df["ReactionID"].tolist()
            cursor.executemany(f"""
                UPDATE {table}
                SET Status = 'Fetched' 
                WHERE ReactionID = ?
            """, [(rid,) for rid in reaction_ids])
            conn.commit() ### TODO "READY" should be "WITHCHEMSPEED" 
        print(f"Fetched {len(df)} reactions marked as 'Ready' and updated their status to 'Fetched'.")
        conn.close()
        return df
    
    except sqlite3.Error as e:
        print(f"Error fetching reactions: {e}")
        conn.rollback()
        conn.close()
        return None
    
    finally:
        try:
            conn.close()
            print("DB close.d")
        except:
            print("Could close the db.")

def build_wf63_payload(df: pd.DataFrame, label: str) -> dict:
    VIAL_ARTICLE_ID = 5                      # 4 mL
    WATER_ARTICLE_ID   = 556                 # water TODO
    TOLUENE_ARTICLE_ID = 502                 # Toluene TODO
    DISP_TOOL_GUID     = "A3662EB7-5735-4CE1-BF41-FFD4160DB057"

    experiments = []

    def asm(article_id: int, amount: float) -> dict:
        """Assembly JSON block for a single dispense"""
        return {
            "ArticleId": article_id,
            "Amount": amount,
            "Unit": 801,                                    
            "AssemblyInstructions": [{
                "AttributeDefinitionCstId": DISP_TOOL_GUID,
                "Value": {"String": "4NH"},
                "Unit": 2600
            }]
        }

    NEEDLE_PARAM = {"ParameterId": 41, "Value": "Needle 2", "Unit": 2600}
    for i, row in df.iterrows():
        nodes = []

        nodes.append({"NodeId": 2412, "TrialNumber": 0})

        nodes.append({
            "NodeId": 2413, "TrialNumber": 0,
            "Articles": [{
                "ArticleId": VIAL_ARTICLE_ID,
                "Assemblies": [asm(int(row["ArticleIDA"]), row["MonomerAVolume"])]
            }],
            "ParameterValues": [NEEDLE_PARAM]
        })

        nodes.append({
            "NodeId": 2414, "TrialNumber": 0,
            "Articles": [{
                "ArticleId": VIAL_ARTICLE_ID,
                "Assemblies": [asm(WATER_ARTICLE_ID, row["SolventAVolume"])]
            }],
            "ParameterValues": [NEEDLE_PARAM]
        })

        if row["AdditiveName"] != "No_additive" and pd.notna(row["ArticleIDAdditive"]):
            nodes.append({
                "NodeId": 2415,
                "TrialNumber": 0,
                "Articles": [{
                    "ArticleId": VIAL_ARTICLE_ID,
                    "Assemblies": [
                        asm(int(row["ArticleIDAdditive"]), row["AdditiveVolume"])
                    ]
                }],
                "ParameterValues": [NEEDLE_PARAM]
            })

        nodes.append({
            "NodeId": 2416, "TrialNumber": 0,
            "ParameterValues": [{
                "ParameterId": 10, "Value": 1, "Unit": 601 
            }]
        })

        nodes.append({
            "NodeId": 2417, "TrialNumber": 0,
            "Articles": [{
                "ArticleId": VIAL_ARTICLE_ID,
                "Assemblies": [
                    # asm(int(row["ArticleIDB"]), row["MonomerBVolume"])
                    asm(TOLUENE_ARTICLE_ID,      row["SolventBVolume"])
                ]
            }],
            "ParameterValues": [NEEDLE_PARAM]
        })

        nodes.append({
            "NodeId": 2418, "TrialNumber": 0,
            "Articles": [{
                "ArticleId": VIAL_ARTICLE_ID,
                "Assemblies": [
                    asm(int(row["ArticleIDB"]), row["MonomerBVolume"]),
                    # asm(TOLUENE_ARTICLE_ID,      row["SolventBVolume"])
                ]
            }],
            "ParameterValues": [NEEDLE_PARAM]
        })

        nodes.append({
            "NodeId": 2419, "TrialNumber": 0,
            "ParameterValues": [
                {"ParameterId": 12, "Value": row["Temperature"], "Unit": 201},  # °C
                {"ParameterId": 10, "Value": row["Time"],        "Unit": 601},  # min
                {"ParameterId": 11, "Value": 0,                  "Unit": 1601} # rpm
            ]
        })

        nodes.append({"NodeId": 2420, "TrialNumber": 0})

        experiments.append({
            "Id": -(i + 1),
            "Nodes": nodes,
            "Products": [{
                "TrialNumber": 0,
                "ArticleId": VIAL_ARTICLE_ID
            }]
        })

    return {
        "PlatformId": 1,
        "Label": label,
        "WorkflowId": 63,
        "Experiments": experiments
    }


def build_wf64_payload(df: pd.DataFrame, label: str) -> dict:
    VIAL_ARTICLE_ID = 5                      # 4 mL
    WATER_ARTICLE_ID   = 556                 # water 
    TOLUENE_ARTICLE_ID = 502                 # Toluene
    METHANOL_ARTICLE_ID = 197         # Methanol T
    DISP_TOOL_GUID     = "A3662EB7-5735-4CE1-BF41-FFD4160DB057"

    experiments = []

    def asm(article_id: int, amount: float) -> dict:
        """Assembly JSON block for a single dispense"""
        return {
            "ArticleId": article_id,
            "Amount": amount,
            "Unit": 801,                                    
            "AssemblyInstructions": [{
                "AttributeDefinitionCstId": DISP_TOOL_GUID,
                "Value": {"String": "4NH"},
                "Unit": 2600
            }]
        }

    NEEDLE_PARAM = {"ParameterId": 41, "Value": "Needle 2", "Unit": 2600}
    for i, row in df.iterrows():
        nodes = []

        nodes.append({"NodeId": 2422, "TrialNumber": 0})

        nodes.append({
            "NodeId": 2423, "TrialNumber": 0,
            "Articles": [{
                "ArticleId": VIAL_ARTICLE_ID,
                "Assemblies": [asm(int(row["ArticleIDA"]), row["MonomerAVolume"])]
            }],
            "ParameterValues": [NEEDLE_PARAM]
        })

        nodes.append({
            "NodeId": 2424, "TrialNumber": 0,
            "Articles": [{
                "ArticleId": VIAL_ARTICLE_ID,
                "Assemblies": [asm(WATER_ARTICLE_ID, row["SolventAVolume"])]
            }],
            "ParameterValues": [NEEDLE_PARAM]
        })

        if row["AdditiveName"] != "No_additive" and pd.notna(row["ArticleIDAdditive"]):
            nodes.append({
                "NodeId": 2426,
                "TrialNumber": 0,
                "Articles": [{
                    "ArticleId": VIAL_ARTICLE_ID,
                    "Assemblies": [
                        asm(int(row["ArticleIDAdditive"]), row["AdditiveVolume"])
                    ]
                }],
                "ParameterValues": [NEEDLE_PARAM]
            })

        nodes.append({
            "NodeId": 2425, "TrialNumber": 0,
            "Articles": [{
                "ArticleId": 6684,
                "Assemblies": [asm(METHANOL_ARTICLE_ID, 1.0)]  # Methanol
            }],
            "ParameterValues": [NEEDLE_PARAM]
        })

        nodes.append({
            "NodeId": 2427, "TrialNumber": 0,
            "Articles": [{
                "ArticleId": VIAL_ARTICLE_ID,
                "Assemblies": [
                    # asm(int(row["ArticleIDB"]), row["MonomerBVolume"])
                    asm(TOLUENE_ARTICLE_ID,      row["SolventBVolume"])
                ]
            }],
            "ParameterValues": [NEEDLE_PARAM]
        })

        nodes.append({
            "NodeId": 2428, "TrialNumber": 0,
            "Articles": [{
                "ArticleId": VIAL_ARTICLE_ID,
                "Assemblies": [
                    asm(int(row["ArticleIDB"]), row["MonomerBVolume"]),
                    # asm(TOLUENE_ARTICLE_ID,      row["SolventBVolume"])
                ]
            }],
            "ParameterValues": [NEEDLE_PARAM]
        })

        nodes.append({
            "NodeId": 2429, "TrialNumber": 0,
            "ParameterValues": [
                {"ParameterId": 12, "Value": row["Temperature"], "Unit": 201},  # °C
                {"ParameterId": 10, "Value": row["Time"],        "Unit": 601},  # min
                {"ParameterId": 11, "Value": 0,                  "Unit": 1601} # rpm
            ]
        })

        nodes.append({"NodeId": 2431, "TrialNumber": 0})

        experiments.append({
            "Id": -(i + 1),
            "Nodes": nodes,
            "Products": [{
                "TrialNumber": 0,
                "ArticleId": VIAL_ARTICLE_ID
            }]
        })

    return {
        "PlatformId": 1,
        "Label": label,
        "WorkflowId": 64,
        "Experiments": experiments,
        "Comment": f"{datetime.now().strftime('%Y-%m-%d %H:%M:%S')} -- Iteration {df['Iteration'].iloc[0]}"
    }



def send_and_queue_run(payload, token):
    """POST to Chemspeed to create a run, then queue it immediately."""
    headers = {
        "Authorization": f"Bearer {token}",
        "accept":        "application/json"
    }

    create_url = f"{API_BASE_URL}/cst-api/v1/production/experimentation/run/create-run"
    resp = requests.post(create_url, headers=headers, json=payload, verify=True)
    resp.raise_for_status()
    result = resp.json().get("result", {})
    run_id = result.get("runId")
    logging.info(f"Response from create-run: {resp.text}")
    if run_id is None:
        raise RuntimeError(f"Failed to get runId from create-run response: {resp.text}")
    logging.info(f"Run created with ID {run_id}")

    queue_url_template = f"{API_BASE_URL}/cst-api/v1/production/experimentation/run/queue-run/{{runID}}"
    queue_url = queue_url_template.format(runID=run_id)
    queue_resp = requests.post(queue_url, headers=headers, verify=True)
    queue_resp.raise_for_status()
    logging.info(f"Run {run_id} queued successfully (status {queue_resp.status_code})")

    return run_id
 
def send_top4_to_chemspeed(WorkflowId=64):
    if WorkflowId not in (63, 64):
        raise ValueError(f"Invalid WorkflowId {WorkflowId!r}; must be 63 or 64.")

    import logging
    logging.basicConfig(level=logging.INFO)
    logger = logging.getLogger(__name__)
    logger.info("Starting to send top 4 reactions to Chemspeed...")
    token = get_token(base_URL=API_BASE_URL)
    df_top = get_ready_reactions()
    logger.info(f"Top 4 reactions: {df_top}")
    
    if WorkflowId == 64:
        payload = build_wf64_payload(df_top, label="GP_Run_Top4")
    elif WorkflowId == 63:
        payload = build_wf63_payload(df_top, label="GP_Run_Top1")  # TODO  update label manually
    else:
        raise ValueError(f"Unknown WorkflowId {WorkflowId!r}; must be 63 or 64.")

    logger.info("Payload built successfully.")
    runID = send_and_queue_run(payload, token) # TODO check 
    # print(f"Run {runID} sent and queued.") # TODO check