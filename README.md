# FinanceFlow 💼

**A self-hosted finance management system for teams — invoice tracking, approval workflows, and reporting.**

Built with Python/Flask + SQLite. No cloud dependencies, no subscription fees. Runs entirely on your own infrastructure.

> Developed by **Nikolas Konstantinou** · v1.0

---

## Table of Contents

- [What it does](#what-it-does)
- [Features](#features)
- [Screenshots](#screenshots)
- [Quick Start — Run on any PC](#quick-start--run-on-any-pc)
- [Deploy on Ubuntu Server / Proxmox LXC](#deploy-on-ubuntu-server--proxmox-lxc)
- [Proxmox LXC Step-by-Step](#proxmox-lxc-step-by-step)
- [Default Login](#default-login)
- [How it works](#how-it-works)
- [Roles & Permissions](#roles--permissions)
- [Approval Flows](#approval-flows)
- [Tech Stack](#tech-stack)

---

## What it does

FinanceFlow is a web-based finance management tool built for small to medium teams. It gives your finance department a central place to:

- Upload and track invoices from any provider
- Automatically extract invoice data using local OCR (no AI credits needed)
- See how much each company is being billed across all invoices
- Submit purchase requests and route them through configurable approval chains
- Get notified in-app and via browser push when action is needed

Everything runs on your own server. No data leaves your network.

---

## Features

### 📄 Invoice Management
- Drag and drop an invoice (PDF, PNG, JPG) and OCR auto-fills the fields
- Captures: Invoice Number, Date, Provider, Service, Net Amount, VAT, Fees, Total
- Asks which company is being billed (your internal companies list)
- Records which payment card was used
- Stores the original file and links it to the invoice record
- Shows who submitted each invoice and when

### 📊 Reports
- Total spend broken down by company
- Top providers by spend
- Monthly invoice breakdown
- Grand totals: Net, VAT, Fees, Total

### 🏢 Companies & Providers
- Manage your internal companies (entities being billed)
- Manage external providers (who you buy from)
- Each shows invoice count and total spend
- Click through to filter invoices per company or provider

### ✅ Approval Requests
- Any user can submit a purchase request with title, amount, category, and justification
- Attach supporting documents (quotes, screenshots)
- Request is routed through a configurable multi-step approval flow
- Each approver approves or rejects with an optional comment
- Once fully approved, the invoice can be uploaded directly to the request
- Requester is notified at every stage

### 🔔 Notifications
- Bell icon in the top bar with unread count
- In-app dropdown showing all recent notifications
- Browser push notifications (Chrome/Edge) — works even when tab is in background
- Notifies approvers when a request needs their action
- Notifies requester when approved or rejected

### 👥 Users & Roles
- Create user accounts with email and password
- Assign roles with granular permission control
- 4 built-in system roles: Super Admin, Finance, Management, Employee
- Create custom roles with any combination of 14 permissions

### ⚙️ Approval Flows
- Build multi-step flows with any number of steps
- Each step can be assigned to a **role** (e.g. "Finance") or a **specific user**
- Notifications are sent to the right person at each step automatically

### 🌙 Dark Mode
- Toggle between light and dark mode from the user menu
- Preference is saved in the browser

---

## Quick Start — Run on any PC

The fastest way to get FinanceFlow running locally on Windows, Mac, or Linux.

**Requirements:** Python 3.8 or higher

### Step 1 — Clone the repository

```bash
git clone https://github.com/nccon/financeflow.git
cd financeflow
```

### Step 2 — Install dependencies

```bash
pip install flask werkzeug pytesseract pillow pdf2image
```

> **Note:** For OCR to work you also need Tesseract installed on your system:
> - **Windows:** Download from https://github.com/UB-Mannheim/tesseract/wiki
> - **Mac:** `brew install tesseract`
> - **Linux:** `sudo apt install tesseract-ocr`
>
> OCR is optional — you can still add invoices manually if Tesseract is not installed.

### Step 3 — Run the app

```bash
python app.py
```

### Step 4 — Open in browser

```
http://localhost:5001
```

---

## Deploy on Ubuntu Server / Proxmox LXC

For a permanent installation that starts automatically and survives reboots.

### Option A — Run the install script

Upload the project to your server, then:

```bash
chmod +x install_ubuntu.sh
./install_ubuntu.sh
```

The script will:
1. Install Python 3, pip, venv, Tesseract OCR, and Poppler
2. Create a Python virtual environment and install all dependencies
3. Initialize the database
4. Open port 5001 in UFW firewall
5. Register FinanceFlow as a **systemd service** (auto-starts on reboot)

### Option B — Manual setup

```bash
# Install system packages
sudo apt update
sudo apt install -y python3 python3-pip python3-venv tesseract-ocr tesseract-ocr-eng poppler-utils

# Create virtual environment
python3 -m venv venv
source venv/bin/activate

# Install Python packages
pip install flask werkzeug pytesseract pillow pdf2image

# Initialize the database
python3 -c "from app import init_db; init_db()"

# Run the app
python3 app.py
```

### Manage the service

```bash
sudo systemctl status financeflow      # Check if running
sudo systemctl restart financeflow     # Restart after changes
sudo systemctl stop financeflow        # Stop
sudo journalctl -u financeflow -f      # Live logs
```

---

## Proxmox LXC Step-by-Step

If you want to run FinanceFlow in an isolated LXC container on Proxmox.

### 1. Download Ubuntu template (on Proxmox node shell)

```bash
pveam update
pveam download local ubuntu-24.04-standard_24.04-2_amd64.tar.zst
```

### 2. Create the container

```bash
pct create 130 local:vztmpl/ubuntu-24.04-standard_24.04-2_amd64.tar.zst \
  --hostname financeflow \
  --memory 512 \
  --swap 512 \
  --cores 1 \
  --rootfs local-lvm:8 \
  --net0 name=eth0,bridge=vmbr0,ip=dhcp,type=veth \
  --nameserver 1.1.1.1 \
  --unprivileged 1 \
  --features nesting=1 \
  --start 1
```

> Change `130` to any unused container ID. Change `local-lvm` to match your storage.

### 3. Get the container's IP

```bash
pct exec 130 -- ip a show eth0
```

### 4. Enable SSH password login (optional, for SCP)

```bash
pct exec 130 -- bash -c "echo 'root:YourPassword' | chpasswd"
pct exec 130 -- bash -c "sed -i 's/#PermitRootLogin prohibit-password/PermitRootLogin yes/' /etc/ssh/sshd_config"
pct exec 130 -- bash -c "sed -i 's/PasswordAuthentication no/PasswordAuthentication yes/' /etc/ssh/sshd_config"
pct exec 130 -- systemctl restart ssh
```

### 5. Transfer the project

**From your PC via SCP:**
```bash
scp financeflow.tar.gz root@192.168.x.x:/root/
```

**Or directly from the Proxmox node:**
```bash
pct push 130 /root/financeflow.tar.gz /root/financeflow.tar.gz
```

### 6. Install inside the container

```bash
pct enter 130
cd /root
tar -xzf financeflow.tar.gz
cd financeflow
chmod +x install_ubuntu.sh
./install_ubuntu.sh
```

### 7. Access the app

```
http://CONTAINER_IP:5001
```

---

## Default Login

| Field    | Value                      |
|----------|----------------------------|
| Email    | admin@financeflow.com      |
| Password | Admin@123                  |

> **Change the default password immediately** after first login via the user menu in the bottom left corner.

---

## How it works

```
Browser  ──►  Flask (app.py)  ──►  SQLite (financeflow.db)
                   │
                   ├── /invoices      Invoice CRUD + OCR extraction
                   ├── /reports       Aggregated spend reports
                   ├── /companies     Internal company management
                   ├── /providers     External provider management
                   ├── /requests      Approval request submission
                   ├── /flows         Approval flow configuration
                   ├── /users         User management
                   ├── /roles         Role & permission management
                   └── /api/*         JSON API for all actions
```

**OCR Pipeline:**
1. User drops a PDF or image onto the upload zone
2. Flask receives the file and passes it to Tesseract via `pytesseract`
3. Raw text is parsed with regex to extract structured fields
4. Extracted data is returned to the browser and fills the form
5. User reviews, selects the company, and saves

**Approval Pipeline:**
1. User submits a request with an assigned flow
2. Step 1 approvers are notified (in-app + browser push)
3. Approver opens the request, reviews, and approves or rejects
4. If approved and more steps remain, next approvers are notified
5. When all steps pass, the requester is notified of full approval
6. Requester can upload the final invoice to the approved request

---

## Roles & Permissions

| Permission         | Description                              |
|--------------------|------------------------------------------|
| view_invoices      | See all invoices in the system           |
| manage_invoices    | Upload and edit invoices                 |
| delete_invoices    | Permanently delete invoices              |
| download_invoices  | Download attached invoice files          |
| view_companies     | View the companies list                  |
| manage_companies   | Add, edit, delete companies              |
| view_providers     | View the providers list                  |
| manage_providers   | Add, edit, delete providers              |
| view_reports       | Access reports and analytics             |
| manage_users       | Create and manage user accounts          |
| manage_roles       | Create and manage roles                  |
| manage_flows       | Create and configure approval flows      |
| create_requests    | Submit approval requests                 |
| approve_requests   | Approve or reject requests               |

### Built-in roles

| Role        | Typical use                                               |
|-------------|-----------------------------------------------------------|
| Super Admin | Full access — system setup, users, roles, everything      |
| Finance     | Manage invoices, companies, providers, reports, approvals |
| Management  | View invoices and reports, approve requests               |
| Employee    | Submit approval requests only                             |

---

## Approval Flows

Flows are fully configurable chains of approval steps. Each step can target:

- A **role** — any active user with that role can action it
- A **specific user** — only that person can action it

**Example flow — "Software Purchase":**
```
Step 1: Finance Approval  (role: Finance)
    ↓
Step 2: Management Sign-off (role: Management)
    ↓
Approved ✓
```

You can create as many flows as you need for different categories or amount thresholds.

---

## Tech Stack

| Layer       | Technology                        |
|-------------|-----------------------------------|
| Backend     | Python 3, Flask                   |
| Database    | SQLite (file-based, zero config)  |
| OCR         | Tesseract via pytesseract         |
| PDF → Image | pdf2image + Poppler               |
| Frontend    | Vanilla HTML, CSS, JavaScript     |
| Fonts       | Google Fonts — Inter              |
| Server      | Flask built-in (dev) or systemd   |

No Node.js. No Docker. No external services. No internet required after install.

---

## File Structure

```
financeflow/
├── app.py                  # Main Flask application
├── install_ubuntu.sh       # Ubuntu/Debian install script
├── requirements.txt        # Python dependencies
├── instance/
│   └── financeflow.db      # SQLite database (auto-created)
├── static/
│   ├── css/
│   │   └── main.css        # All styles + dark mode
│   ├── js/
│   │   └── main.js         # Shared JS utilities
│   └── uploads/
│       ├── invoices/       # Uploaded invoice files
│       └── requests/       # Uploaded request documents
└── templates/
    ├── base.html           # Sidebar, topbar, notifications
    ├── login.html
    ├── dashboard.html
    ├── invoices.html
    ├── upload_invoice.html
    ├── view_invoice.html
    ├── reports.html
    ├── companies.html
    ├── providers.html
    ├── requests.html
    ├── new_request.html
    ├── view_request.html
    ├── flows.html
    ├── users.html
    └── roles.html
```

---

## License

MIT License — free to use, modify, and distribute.

---

*FinanceFlow v1.0 — Developed by Nikolas Konstantinou*
