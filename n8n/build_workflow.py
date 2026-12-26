"""Write the n8n workflow file. In n8n: Workflows > Import from file > monthly_report.json, then choose your credentials."""
import json
from pathlib import Path

SERVICE = "http://reporting:8000"     # name of the service in docker-compose.yml
API = {"httpHeaderAuth": {"id": "SET_IN_N8N", "name": "Reporting API key"}}
BOT = {"telegramApi": {"id": "SET_IN_N8N", "name": "Telegram bot"}}
CHAT = "SET_YOUR_CHAT_ID"
APPROVER = "SET_APPROVER_NAME"          # saved in the log. Telegram does not tell the workflow who pressed the button, so use a private chat
nodes, links = [], {}


def node(name, kind, version, x, y, parameters, **extra):
    nodes.append({"id": f"node-{len(nodes) + 1}", "name": name, "type": f"n8n-nodes-base.{kind}", "typeVersion": version,
                  "position": [x, y], "parameters": parameters, **extra})


def link(source, *targets):
    links[source] = {"main": [[{"node": t, "type": "main", "index": 0}] if t else [] for t in targets]}


def post(name, x, y, path, body, minutes):
    node(name, "httpRequest", 4.2, x, y, {
        "method": "POST", "url": f"={SERVICE}{path}", "authentication": "genericCredentialType", "genericAuthType": "httpHeaderAuth",
        "sendBody": True, "specifyBody": "json", "jsonBody": body, "options": {"timeout": minutes * 60000}},
        credentials=API, onError="continueErrorOutput")


def message(name, x, y, text):
    node(name, "telegram", 1.2, x, y, {"chatId": CHAT, "text": text, "additionalFields": {"appendAttribution": False, "parse_mode": "HTML"}},
         credentials=BOT)


def yes(name, x, y, left, right=None):
    operator = {"type": "string", "operation": "equals"} if right else {"type": "boolean", "operation": "true", "singleValue": True}
    node(name, "if", 2, x, y, {"conditions": {"options": {"caseSensitive": True, "leftValue": "", "typeValidation": "strict"}, "combinator": "and",
                                              "conditions": [{"id": name, "leftValue": left, "rightValue": right or "", "operator": operator}]}, "options": {}})


SAFE = ".replace(/&/g, '&amp;').replace(/</g, '&lt;')"
PLAIN = ".replace(/[_*`\\[\\]]/g, ' ')"     # this message is sent as Markdown: a single _ or * would make Telegram refuse it
RUN = "$('Run the report').item.json"

node("On day 5 at 08:00", "scheduleTrigger", 1.2, 0, 0, {"rule": {"interval": [{"field": "cronExpression", "expression": "0 8 5 * *"}]}})
post("Run the report", 220, 0, "/runs", "={}", 10)
yes("Ready for approval?", 440, -100, "={{ $json.status }}", "waiting")
node("Ask for approval", "telegram", 1.2, 680, -200, {
    "operation": "sendAndWait", "chatId": CHAT, "responseType": "approval",
    "message": "=Company report {{ $json.month }}, run {{ $json.run_id }}\n\n{{ $json.summary.join('\\n') }}\n\n"
               "Warnings to read:\n{{ $json.checks.map(c => ('- ' + c.check_name + ': ' + c.detail).slice(0, 400)" + PLAIN + ").join('\\n') || 'none' }}",
    "approvalOptions": {"values": {"approvalType": "double", "approveLabel": "Approve", "disapproveLabel": "Reject"}},
    "options": {"limitWaitTime": {"values": {"limitType": "afterTimeInterval", "resumeAmount": 5, "resumeUnit": "days"}}, "appendAttribution": False}},
    credentials=BOT)
# No answer in 5 days gives no "approved" value. That must not count as a rejection or an approval.
yes("Was there an answer?", 900, -200, "={{ $json.data?.approved !== undefined }}")
post("Save the decision", 1120, -300, f"/runs/{{{{ {RUN}.run_id }}}}/decision",
     '={{ JSON.stringify({ approve: $json.data.approved, person: "' + APPROVER + '", note: "Decided in Telegram" }) }}', 2)
message("Confirm", 1360, -380, "=Run {{ $json.run_id }} is <b>{{ $json.status }}</b>.{{ $json.status === 'approved' ? ' The Power BI files are updated.' : '' }}")
message("No answer", 1120, -100, f"=Run {{{{ {RUN}.run_id }}}} had no answer in 5 days. It is still waiting and nothing was released.")
message("Report stopped", 680, 20, f"=<b>Report {{{{ $json.month }}}} is {{{{ $json.status }}}}</b>\n{{{{ ($json.message || ''){SAFE} }}}}\nNothing was released.")
message("Service problem", 440, 220, f"=<b>The reporting service did not answer correctly.</b>\n{{{{ String($json.error?.message || $json.error || 'unknown error'){SAFE} }}}}")

link("On day 5 at 08:00", "Run the report")
link("Run the report", "Ready for approval?", "Service problem")
link("Ready for approval?", "Ask for approval", "Report stopped")
link("Ask for approval", "Was there an answer?")
link("Was there an answer?", "Save the decision", "No answer")
link("Save the decision", "Confirm", "Service problem")

if __name__ == "__main__":
    workflow = {"name": "Monthly company report", "nodes": nodes, "connections": links, "active": False,
                "settings": {"executionOrder": "v1", "timezone": "Europe/Dublin"}}
    Path(__file__).with_name("monthly_report.json").write_text(json.dumps(workflow, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    print(len(nodes), "nodes")
