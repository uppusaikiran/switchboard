<img src="assets/logo.svg" width="96" height="96" alt="switchboard logo: an operator in a headset with cables to three desks">

# switchboard

**An operations switchboard of AI agents.** Ask in plain language; an operator agent routes
the request to specialist desks for orders, tickets, workflows and EC2. Each desk is its own
[MCP](https://modelcontextprotocol.io) server, and the whole switchboard is served to other
agents over [A2A](https://a2a-protocol.org).

```console
$ switchboard ask "ORD004 is paid: start fulfilment and file a ticket to track it"
Started order-fulfilment run WF-3 (step 1/4: Payment capture) and moved ORD004 from
Pending to Processing. Filed OPS-3 "Track fulfilment of ORD004" (Task, Medium).
# (answers are written by the model, so wording varies)

$ switchboard desks
orders     Look up, create and advance customer orders.
           tools: get_order, list_orders, create_order, update_order_status
tickets    Search, file, comment on and move Jira-style tickets.
           tools: search_issues, get_issue, create_issue, update_issue, add_comment, …
workflows  Start, advance, cancel and retry multi-step business workflows.
           tools: list_templates, list_runs, get_run, start_run, complete_step, …
ec2        Launch, list and terminate switchboard-managed EC2 instances (dry run unless …).
           tools: launch_instances, list_instances, terminate_instance
```

## How it fits together

```
 other agents ──A2A (JSON-RPC, 1.0 + 0.3)──▶ switchboard serve
 you ──────────────────────────────────────▶ switchboard ask
                                                   │
                                          Operator agent (routes, combines)
                               ┌───────────────┬───┴───────────┬───────────────┐
                           orders_desk    tickets_desk   workflows_desk     ec2_desk     ← desk agents
                               │ stdio         │ stdio         │ stdio          │ stdio
                         MCP: orders     MCP: tickets   MCP: workflows    MCP: ec2      ← tool servers
                           SQLite       Jira-style JQL   Temporal-style     boto3
```

The operator calls desks as tools, so one request can span several of them. Desks only act
through their MCP tools and report tool errors as they are, rather than guessing.

## Install

```bash
pip install "switchboard-agents[all] @ git+https://github.com/uppusaikiran/switchboard"
export OPENAI_API_KEY=...        # agents run on the OpenAI Agents SDK
```

Python 3.11+. The `aws` extra (included in `all`) adds boto3 for the EC2 desk.

## Commands

| Command | What it does |
|---|---|
| `switchboard ask PROMPT… [--desks a,b]` | One request, answered in the terminal |
| `switchboard serve [--desks a,b] [--port 10000]` | Serve as an A2A agent; card at `/.well-known/agent-card.json` |
| `switchboard mcp DESK [--transport stdio\|streamable-http]` | Run one desk as a plain MCP server, no LLM needed |
| `switchboard desks` | List desks and their tools |

### Use a desk from any MCP client

Every desk works on its own in Claude, Cursor or any MCP client:

```json
{ "mcpServers": { "tickets": { "command": "switchboard", "args": ["mcp", "tickets"] } } }
```

### Call it from another agent

```bash
curl -s localhost:10000/ -H 'A2A-Version: 1.0' -H 'Content-Type: application/json' -d '{
  "jsonrpc": "2.0", "id": 1, "method": "SendMessage",
  "params": {"message": {"messageId": "1", "role": "ROLE_USER",
                         "parts": [{"text": "Which workflows are stuck?"}]}}}'
```

A2A 0.3 clients (`message/send`) are answered too.

## The desks

| Desk | Backing store | Guard rails |
|---|---|---|
| **orders** | SQLite at `$SWITCHBOARD_DATA_DIR/orders.db` (default `~/.local/share/switchboard`), seeded with demo orders | Only valid moves: Shipped can become Delivered or Returned, never Pending |
| **tickets** | In memory, seeded | Real JQL subset: `field = v`, `!=`, `text ~ "words"`, joined by `AND`; anything else is an error, never ignored. Workflow transitions enforced |
| **workflows** | In memory, seeded, three templates | Steps advance in order; cancel skips the rest; retry resumes from the failed step, at most 3 times |
| **ec2** | Your AWS account | **Dry run unless `SWITCHBOARD_EC2_LIVE=1`.** Launch settings come from the environment, not the model. Only instances it launched (tag `managed-by=switchboard`) can be listed or terminated. At most 3 per launch |

EC2 settings: `AWS_REGION`, `SWITCHBOARD_EC2_AMI`, `SWITCHBOARD_EC2_INSTANCE_TYPE` (default
`t3.micro`), `SWITCHBOARD_EC2_KEY_NAME`, `SWITCHBOARD_EC2_SECURITY_GROUPS` (comma separated),
plus the usual AWS credential chain. Set `SWITCHBOARD_MODEL` to pick the OpenAI model.

Read-only tools carry MCP `readOnlyHint` and destructive ones `destructiveHint`, so clients
that ask before risky calls can tell them apart.

## Develop

```bash
pip install -e ".[dev]"
ruff check . && ruff format --check . && pytest
```

Tests need no API keys: desks are exercised in process and over real stdio through the
Agents SDK, the A2A server through both protocol versions with a stand-in responder, and EC2
against stubbed AWS responses.

## History

Started in April 2025 as *Nexus*, a hackathon demo wiring OpenAI Agents to MCP servers and
Google's then-new A2A sample code. 2.0 is a rewrite on the official MCP 2 and A2A 1.0 SDKs;
the hackathon version no longer runs on current MCP and is preserved at tag `v1-hackathon`.

## License

MIT
