import os

import requests
from dotenv import load_dotenv

load_dotenv()


# The links below have no signature, so they don't download. To test this, replace them with real signed URLs.
def send_simple_message_templates():
    response = requests.post(
		"https://api.mailgun.net/v3/sickleandtorch.com/messages",
		auth=("api", os.getenv('MAILGUN_API_KEY')),
		data={"from": "Sickle & Torch<mob@sickleandtorch.com>",
			"to": "privatemob@sickleandtorch.com",
			"subject": "Downloads that expire",
			"text": """
Signed URLs:
  Sickle & Torch - Forbidden Citadel of the Panopticon Overmind - 5E.zip: https://storage.googleapis.com/typedef/sickle%26torch/Sickle%20%26%20Torch%20-%20Forbidden%20Citadel%20of%20the%20Panopticon%20Overmind%20-%205E.zip
  Sickle & Torch - Rulebook - 5E.zip: https://storage.googleapis.com/typedef/sickle%26torch/Sickle%20%26%20Torch%20-%20Rulebook%20-%205E.zip
  Sickle & Torch - Rulebook - DCC.zip: https://storage.googleapis.com/typedef/sickle%26torch/Sickle%20%26%20Torch%20-%20Rulebook%20-%20DCC.zip
  Sickle & Torch - Rulebook - Shadowdark.zip: https://storage.googleapis.com/typedef/sickle%26torch/Sickle%20%26%20Torch%20-%20Rulebook%20-%20Shadowdark.zip
  Sickle & Torch - Thrall Hold of the Blood Bailiff + Roving Alcazar of the Golden Principal + Perilous Chapel of the Omni-Patriarch + Forbidden Citadel of the Panopticon Overmind - 5E.zip: https://storage.googleapis.com/typedef/sickle%26torch/Sickle%20%26%20Torch%20-%20Thrall%20Hold%20of%20the%20Blood%20Bailiff%20%2B%20Roving%20Alcazar%20of%20the%20Golden%20Principal%20%2B%20Perilous%20Chapel%20of%20the%20Omni-Patriarch%20%2B%20Forbidden%20Citadel%20of%20the%20Panopticon%20Overmind%20-%205E.zip
  Sickle & Torch - Thrall Hold of the Blood Bailiff + Roving Alcazar of the Golden Principal + Perilous Chapel of the Omni-Patriarch + Forbidden Citadel of the Panopticon Overmind - Shadowdark.zip: https://storage.googleapis.com/typedef/sickle%26torch/Sickle%20%26%20Torch%20-%20Thrall%20Hold%20of%20the%20Blood%20Bailiff%20%2B%20Roving%20Alcazar%20of%20the%20Golden%20Principal%20%2B%20Perilous%20Chapel%20of%20the%20Omni-Patriarch%20%2B%20Forbidden%20Citadel%20of%20the%20Panopticon%20Overmind%20-%20Shadowdark.zip
  Sickle & Torch - all - 5E.zip: https://storage.googleapis.com/typedef/sickle%26torch/Sickle%20%26%20Torch%20-%20all%20-%205E.zip
  Sickle & Torch - all - DCC.zip: https://storage.googleapis.com/typedef/sickle%26torch/Sickle%20%26%20Torch%20-%20all%20-%20DCC.zip
  Sickle & Torch - all - Shadowdark.zip: https://storage.googleapis.com/typedef/sickle%26torch/Sickle%20%26%20Torch%20-%20all%20-%20Shadowdark.zip
  Sickle & Torch - all.zip: https://storage.googleapis.com/typedef/sickle%26torch/Sickle%20%26%20Torch%20-%20all.zip
			"""
		})

    print(f"Status: {response.status_code}")
    print(f"Response: {response.text}")
    print(f"API Key set: {bool(os.getenv('MAILGUN_API_KEY'))}")
    return response


if __name__ == "__main__":
    send_simple_message_templates()
