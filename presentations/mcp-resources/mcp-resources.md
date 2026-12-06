---
marp: true
paginate: true
title: MCP Resources for ScoutBot
description: What MCP resources are, and one resource ScoutBot could read in its workflow.
style: |
  :root {
    --ink: #1d2433;
    --muted: #5b6478;
    --accent: #e4572e;
    --accent-soft: #fdebe5;
    --code-bg: #f4f5f8;
  }
  section {
    font-family: "Inter", "Helvetica Neue", Arial, sans-serif;
    color: var(--ink);
    background: #ffffff;
    padding: 56px 72px;
    font-size: 26px;
    line-height: 1.45;
  }
  h1 { color: var(--ink); font-size: 1.7em; margin-bottom: 0.2em; }
  h2 { color: var(--accent); font-size: 1.15em; margin-top: 0; }
  strong { color: var(--accent); }
  code { background: var(--code-bg); border-radius: 4px; padding: 0 4px; }
  pre { background: var(--code-bg); border-left: 4px solid var(--accent); border-radius: 6px; font-size: 0.68em; }
  pre code { background: none; padding: 0; }
  table { font-size: 0.8em; border-collapse: collapse; }
  th { background: var(--ink); color: #fff; }
  td, th { padding: 8px 14px; }
  section::after { color: var(--muted); font-size: 0.6em; }
  section.lead { background: var(--ink); color: #fff; justify-content: center; }
  section.lead h1 { color: #fff; font-size: 2.2em; }
  section.lead h2 { color: var(--accent); }
  section.lead p { color: #c9cfdc; }
  h6 { color: var(--muted); font-size: 0.6em; font-weight: normal; margin-top: 0.6em; }
  blockquote { background: var(--accent-soft); border-left: none; border-radius: 8px; padding: 12px 18px; color: var(--ink); margin: 0.6em 0; }
  blockquote::before, blockquote::after { content: none; }
---

<!-- _class: lead -->
<!-- _paginate: false -->

# MCP Resources

## Context the app reads, not tools the model calls

One example for ScoutBot: a customer's recent orders

---

# Three things an MCP server offers

| Primitive | Who decides to use it | ScoutBot today |
| --- | --- | --- |
| **Tools** | the model | `get_order_status`, `issue_refund` |
| **Resources** | the application | *none yet* |
| **Prompts** | the user | *none* |

> A **resource** is read-only data behind a URI. The client chooses when to read it and what to do with it. No model call is needed to fetch it.

---

# A resource in four facts

- **Identified by a URI**: `orders://customers/1001/recent`
- **Typed content**: text or binary, with a MIME type (`application/json`)
- **Templates** for families of resources: `orders://customers/{customer_id}/recent`
- **Protocol methods**: `resources/list`, `resources/templates/list`, `resources/read`, and optionally `resources/subscribe` for change notifications

###### Spec: modelcontextprotocol.io, "Resources" (server features). Each fact follows on its own slide.

---

# 1. URI

A **URI** names a piece of data and says where to find it, like a web link.

```text
orders://customers/1001/recent
└─┬──┘   └─────────┬─────────┘
scheme            path
```

- The **server** chooses the scheme and the paths; `orders` is not a standard
- The client reads data by URI only; it never needs to know how the server stores it

---

# 2. MIME type

A **MIME type** is a label for the content's format, so the client knows how to read it.

| MIME type | Content | Sent as |
| --- | --- | --- |
| `application/json` | structured data | `text` |
| `text/markdown` | a document | `text` |
| `image/png` | an image | `blob` (base64) |

> Our orders are JSON text: the client can parse them or pass them to the model as they are.

---

# 3. Template

A **template** is a URI with placeholders. One template stands for many resources.

```text
orders://customers/{customer_id}/recent      template
orders://customers/1001/recent               customer 1001
orders://customers/2002/recent               customer 2002
```

- The client fills in the placeholder; the server gets it as a parameter
- Without templates, the server would list one resource per customer

---

# 4. Protocol methods

MCP is **request and response**: the client sends a named request, the server answers.

| Method | The client sends | The server answers |
| --- | --- | --- |
| `resources/list` | nothing (optional: a page cursor) | URIs, names, MIME types |
| `resources/templates/list` | nothing (optional: a page cursor) | URI templates |
| `resources/read` | a `uri` | the content |
| `resources/subscribe` | a `uri` | nothing now; a notice later |

###### The two list methods ask "what is there?", so they need no input. Read and subscribe ask about one resource, so they take its URI.

---

# Read and subscribe: both take a URI

```text
client                                    server
resources/read       {uri}         ──►
                                   ◄──    {contents: [{uri, mimeType, text}]}

resources/subscribe  {uri}         ──►
                                   ◄──    {}   ok, nothing more
                ... the customer places an order ...
                                   ◄──    notifications/resources/updated {uri}
resources/read       {uri}         ──►
                                   ◄──    {contents: [...]}   the new orders
```

- **read** returns the content now
- **subscribe** returns nothing; it asks the server to send a notice when the content changes
- The notice holds only the URI, not the content: the client **reads again**

###### Optional: a server says in its capabilities if it supports subscribing. Stop with resources/unsubscribe.

---

# The ScoutBot problem

*"I returned my order last week. Please refund the full amount."*

- Customers rarely know their **order id**
- Today the tool model must guess, or ask the customer, and often stops
- The workflow already **knows the customer** (`get_customer` runs first)

> The workflow can fetch the customer's recent orders itself, before the model runs, and the model then picks the right one.

---

# The big picture: ScoutBot's graph

```text
ticket
  │
  ▼
get_customer ──► recall_memory ──► ★ read recent orders ──► use_tools
(who wrote?)     (what do we        (new: MCP resource)       (MCP tools: order
                  remember?)                                   status, refund)
                                                                   │
  ┌────────────────────────────────────────────────────────────────┘
  ▼
retrieval ──► triage ──► draft_reply ──► needs a human? ── no ──► done
(policy        (category,                     │ yes
 search)        priority)                     ▼
                                         human_review ──► refund paid or declined ──► done
```

- **★ is the only new step**; every node after it stays as it is
- It sits before `use_tools`, so the tool model already sees the orders

---

# Where the resource fits

```text
recall_memory ──► read orders://customers/1001/recent ──► use_tools ──► ...
                     (application, no model)               (model sees
                                                            <recent_orders>)
```

- The **workflow** reads the resource; the model never chooses the URI
- The customer id comes from **our record**, never from the ticket text
- The orders go into the prompt as **untrusted data**, inside tags

---

# Server: a resource template

```python
import json
from mcp.server.fastmcp import FastMCP

server = FastMCP("order-status")


@server.resource(
    "orders://customers/{customer_id}/recent",
    name="recent_orders",
    description="A customer's recent orders, newest first.",
    mime_type="application/json",
)
def recent_orders(customer_id: str) -> str:
    """Up to five orders: id, amount paid, status. No addresses."""

    orders = load_orders(customer_id)[:5]  # your order store

    return json.dumps([
        {"order_id": o.id, "amount_paid": o.amount_paid, "status": o.status}
        for o in orders
    ])
```

###### The template parameter `{customer_id}` becomes the function argument.

---

# Client: the workflow reads it

```python
from mcp import ClientSession


async def recent_orders(session: ClientSession, customer_id: str) -> str:
    """The customer's recent orders as JSON text; empty list if none."""

    result = await session.read_resource(f"orders://customers/{customer_id}/recent")

    return result.contents[0].text


# In the tool step, before the model runs:
orders = await recent_orders(session, customer.id)
prompt += f"<recent_orders>\n{orders}\n</recent_orders>"
```

###### Tested with the MCP Python SDK 1.30 over an in-memory session.

---

# Resource or tool?

| When you need... | Reach for | Why |
| --- | --- | --- |
| context that every run needs | a **resource** | the app reads it; no model turn spent |
| an action, or data only some tickets need | a **tool** | the model decides when |
| data that changes while a run waits | a **subscribed resource** | the server notifies the client |

> For ScoutBot: **recent orders** as a resource, **order status and refunds** stay tools.

---

<!-- _class: lead -->

# Takeaways

Resources are **application-controlled** context behind a URI

ScoutBot can read a customer's **recent orders** before the model runs

The customer id comes from **our record**, and the content stays **untrusted**
