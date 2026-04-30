from flask import Flask, render_template, request, redirect, url_for, session, jsonify, send_from_directory, flash
import sqlite3, os, hashlib, secrets, json, re, io
from datetime import datetime
from functools import wraps
from werkzeug.utils import secure_filename

app = Flask(__name__)
app.secret_key = secrets.token_hex(32)

BASE_DIR = os.path.dirname(__file__)
UPLOAD_INVOICES = os.path.join(BASE_DIR, 'static', 'uploads', 'invoices')
UPLOAD_REQUESTS = os.path.join(BASE_DIR, 'static', 'uploads', 'requests')
DB_PATH = os.path.join(BASE_DIR, 'instance', 'financeflow.db')

for d in [UPLOAD_INVOICES, UPLOAD_REQUESTS, os.path.dirname(DB_PATH)]:
    os.makedirs(d, exist_ok=True)

ALLOWED = {'pdf', 'png', 'jpg', 'jpeg', 'docx', 'xlsx'}
app.config['MAX_CONTENT_LENGTH'] = 20 * 1024 * 1024

# ─────────────────────────────────────────
#  DATABASE
# ─────────────────────────────────────────

def get_db():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn

def init_db():
    conn = get_db()
    c = conn.cursor()
    c.executescript('''
        CREATE TABLE IF NOT EXISTS roles (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            description TEXT,
            permissions TEXT DEFAULT '{}',
            is_system INTEGER DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            fullname TEXT NOT NULL,
            email TEXT NOT NULL UNIQUE,
            password TEXT NOT NULL,
            role_id INTEGER,
            department TEXT,
            is_active INTEGER DEFAULT 1,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (role_id) REFERENCES roles(id)
        );

        CREATE TABLE IF NOT EXISTS companies (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            description TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS providers (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            description TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS invoices (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            invoice_number TEXT,
            provider_id INTEGER,
            provider_name_raw TEXT,
            company_id INTEGER NOT NULL,
            service TEXT,
            description TEXT,
            amount REAL NOT NULL DEFAULT 0,
            vat_rate REAL DEFAULT 0,
            vat_amount REAL DEFAULT 0,
            fees REAL DEFAULT 0,
            total_amount REAL NOT NULL DEFAULT 0,
            invoice_date DATE,
            payment_card TEXT DEFAULT '',
            file_path TEXT,
            file_name TEXT,
            ocr_raw TEXT,
            uploaded_by INTEGER NOT NULL,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (company_id) REFERENCES companies(id),
            FOREIGN KEY (provider_id) REFERENCES providers(id),
            FOREIGN KEY (uploaded_by) REFERENCES users(id)
        );

        CREATE TABLE IF NOT EXISTS notifications (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            user_id INTEGER NOT NULL,
            type TEXT DEFAULT 'info',
            title TEXT NOT NULL,
            body TEXT,
            url TEXT,
            is_read INTEGER DEFAULT 0,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (user_id) REFERENCES users(id)
        );

        CREATE TABLE IF NOT EXISTS approval_flows (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL UNIQUE,
            description TEXT,
            category TEXT,
            amount_threshold REAL DEFAULT 0,
            steps TEXT NOT NULL DEFAULT '[]',
            is_active INTEGER DEFAULT 1,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
        );

        CREATE TABLE IF NOT EXISTS approval_requests (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            title TEXT NOT NULL,
            description TEXT,
            category TEXT,
            amount REAL DEFAULT 0,
            flow_id INTEGER,
            current_step INTEGER DEFAULT 0,
            status TEXT DEFAULT 'pending',
            requester_id INTEGER NOT NULL,
            invoice_path TEXT,
            invoice_name TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (flow_id) REFERENCES approval_flows(id),
            FOREIGN KEY (requester_id) REFERENCES users(id)
        );

        CREATE TABLE IF NOT EXISTS approval_actions (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            request_id INTEGER NOT NULL,
            step_index INTEGER NOT NULL,
            actor_id INTEGER NOT NULL,
            action TEXT NOT NULL,
            comment TEXT,
            created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
            FOREIGN KEY (request_id) REFERENCES approval_requests(id),
            FOREIGN KEY (actor_id) REFERENCES users(id)
        );
    ''')

    # System roles
    default_roles = [
        ('Super Admin', 'Full access', json.dumps({p: True for p in [
            'view_invoices','manage_invoices','delete_invoices','download_invoices',
            'view_companies','manage_companies','view_providers','manage_providers',
            'view_reports','manage_users','manage_roles','manage_flows',
            'create_requests','approve_requests'
        ]}), 1),
        ('Finance', 'Finance department', json.dumps({
            'view_invoices': True, 'manage_invoices': True, 'delete_invoices': False,
            'download_invoices': True, 'view_companies': True, 'manage_companies': True,
            'view_providers': True, 'manage_providers': True, 'view_reports': True,
            'manage_users': False, 'manage_roles': False, 'manage_flows': False,
            'create_requests': True, 'approve_requests': True
        }), 1),
        ('Management', 'Management level', json.dumps({
            'view_invoices': True, 'manage_invoices': False, 'delete_invoices': False,
            'download_invoices': True, 'view_companies': True, 'manage_companies': False,
            'view_providers': True, 'manage_providers': False, 'view_reports': True,
            'manage_users': False, 'manage_roles': False, 'manage_flows': False,
            'create_requests': True, 'approve_requests': True
        }), 1),
        ('Employee', 'Standard employee', json.dumps({
            'view_invoices': False, 'manage_invoices': False, 'delete_invoices': False,
            'download_invoices': False, 'view_companies': False, 'manage_companies': False,
            'view_providers': False, 'manage_providers': False, 'view_reports': False,
            'manage_users': False, 'manage_roles': False, 'manage_flows': False,
            'create_requests': True, 'approve_requests': False
        }), 1),
    ]
    for r in default_roles:
        c.execute('INSERT OR IGNORE INTO roles (name,description,permissions,is_system) VALUES (?,?,?,?)', r)

    c.execute('SELECT id FROM roles WHERE name="Super Admin"')
    sa = c.fetchone()
    if sa:
        c.execute('SELECT id FROM users WHERE email="admin@financeflow.com"')
        if not c.fetchone():
            c.execute('INSERT INTO users (fullname,email,password,role_id,department) VALUES (?,?,?,?,?)',
                ('Super Admin', 'admin@financeflow.com', hash_pw('Admin@123'), sa[0], 'Administration'))

    # Migrate existing DB — add new columns if missing
    try:
        c.execute('ALTER TABLE invoices ADD COLUMN fees REAL DEFAULT 0')
    except: pass
    try:
        c.execute('ALTER TABLE invoices ADD COLUMN payment_card TEXT DEFAULT ""')
    except: pass

    conn.commit()
    conn.close()

# ─────────────────────────────────────────
#  HELPERS
# ─────────────────────────────────────────

def hash_pw(p): return hashlib.sha256(p.encode()).hexdigest()

def allowed_file(f): return '.' in f and f.rsplit('.',1)[1].lower() in ALLOWED

def save_file(file, folder):
    if not file or not file.filename or not allowed_file(file.filename):
        return None, None
    orig = file.filename
    fn = datetime.now().strftime('%Y%m%d_%H%M%S_') + secure_filename(orig)
    file.save(os.path.join(folder, fn))
    return fn, orig

def get_user():
    if 'uid' not in session: return None
    conn = get_db()
    u = conn.execute('SELECT u.*,r.name as role_name,r.permissions FROM users u LEFT JOIN roles r ON u.role_id=r.id WHERE u.id=? AND u.is_active=1', (session['uid'],)).fetchone()
    conn.close()
    return u

def has_perm(user, perm):
    if not user: return False
    if user['role_name'] == 'Super Admin': return True
    try: return bool(json.loads(user['permissions'] or '{}').get(perm))
    except: return False

def login_required(f):
    @wraps(f)
    def dec(*a, **kw):
        if 'uid' not in session: return redirect(url_for('login'))
        return f(*a, **kw)
    return dec

def perm_required(perm):
    def decorator(f):
        @wraps(f)
        def dec(*a, **kw):
            u = get_user()
            if not u: return redirect(url_for('login'))
            if not has_perm(u, perm): return jsonify({'error': 'Access denied'}), 403
            return f(*a, **kw)
        return dec
    return decorator

@app.template_filter('fromjson')
def fromjson(s):
    try: return json.loads(s or '{}')
    except: return {}

@app.template_filter('tojson_safe')
def tojson_safe(obj):
    if hasattr(obj, 'keys'):
        obj = {k: obj[k] for k in obj.keys()}
    return json.dumps(obj, default=str)

@app.context_processor
def ctx():
    u = get_user()
    return {'me': u, 'has_perm': has_perm}

# ─────────────────────────────────────────
#  OCR
# ─────────────────────────────────────────

def ocr_to_text(file_bytes, ext):
    import pytesseract
    from PIL import Image
    if ext == 'pdf':
        try:
            from pdf2image import convert_from_bytes
            pages = convert_from_bytes(file_bytes, dpi=200)
            return '\n'.join(pytesseract.image_to_string(p) for p in pages)
        except ImportError:
            img = Image.open(io.BytesIO(file_bytes))
            return pytesseract.image_to_string(img)
    else:
        img = Image.open(io.BytesIO(file_bytes))
        w, h = img.size
        if w < 1400:
            img = img.resize((int(w*1400/w), int(h*1400/w)), Image.LANCZOS)
        return pytesseract.image_to_string(img)

def parse_invoice(text):
    r = {'invoice_number':'','invoice_date':'','service':'','description':'',
         'amount':'','vat_rate':'','total_amount':'','provider_name':''}
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    full = '\n'.join(lines)

    # Invoice number
    for pat in [r'invoice\s*(?:no|number|#|nr)[:\s.#]*([A-Z0-9][\w\-/]{2,20})',
                r'\b(INV[-/]?\d{3,})\b', r'\b([A-Z]{2,4}[-/]\d{3,})\b']:
        m = re.search(pat, full, re.I)
        if m: r['invoice_number'] = m.group(1).strip(); break

    # Date
    def parse_date(raw):
        for fmt in ['%Y-%m-%d','%d/%m/%Y','%m/%d/%Y','%d.%m.%Y','%d-%m-%Y',
                    '%d %B %Y','%d %b %Y','%B %d, %Y','%d/%m/%y','%d.%m.%y']:
            try: return datetime.strptime(raw.strip(), fmt).strftime('%Y-%m-%d')
            except: pass
        return ''
    for pat in [r'(?:invoice\s*date|date)[:\s]+(\d{1,2}[/.\-]\d{1,2}[/.\-]\d{2,4})',
                r'\b(\d{4}[-/]\d{2}[-/]\d{2})\b', r'\b(\d{1,2}[/.\-]\d{1,2}[/.\-]\d{4})\b',
                r'\b(\d{1,2}\s+(?:Jan|Feb|Mar|Apr|May|Jun|Jul|Aug|Sep|Oct|Nov|Dec)[a-z]*\s+\d{4})\b']:
        m = re.search(pat, full, re.I)
        if m:
            d = parse_date(m.group(1))
            if d: r['invoice_date'] = d; break

    # VAT
    for pat in [r'vat\s*(?:rate)?[:\s]+(\d{1,2}(?:[.,]\d)?)\s*%',
                r'(\d{1,2})\s*%\s*vat', r'tax[:\s]+(\d{1,2})\s*%']:
        m = re.search(pat, full, re.I)
        if m: r['vat_rate'] = m.group(1).replace(',','.'); break

    def clean_num(s):
        s = s.strip().replace(' ','').replace(',','.')
        if s.count('.') > 1: s = s.replace('.','', s.count('.')-1)
        try: return str(round(float(s),2))
        except: return ''

    def find_amt(patterns):
        for pat in patterns:
            m = re.search(pat, full, re.I)
            if m: v = clean_num(m.group(1)); return v if v else ''
        return ''

    r['amount'] = find_amt([
        r'(?:subtotal|net\s*amount|amount\s*excl\.?\s*(?:vat|tax)|net)[:\s]+(?:[€£$]|EUR)?\s*([\d,.\s]+)',
        r'(?:total\s*excl|excl\.?\s*vat)[:\s]+(?:[€£$]|EUR)?\s*([\d,.\s]+)',
    ])
    r['total_amount'] = find_amt([
        r'(?:total\s*(?:incl|inc|with)\.?\s*(?:vat|tax)|grand\s*total|amount\s*due|total\s*due)[:\s]+(?:[€£$]|EUR)?\s*([\d,.\s]+)',
        r'(?:^|\n|\s)total[:\s]+(?:[€£$]|EUR)?\s*([\d,.\s]+)',
    ])

    if r['total_amount'] and not r['amount'] and r['vat_rate']:
        try:
            t, v = float(r['total_amount']), float(r['vat_rate'])
            r['amount'] = str(round(t/(1+v/100), 2))
        except: pass

    # Provider name — first non-numeric meaningful line
    skip = re.compile(r'invoice|date|total|vat|tax|amount|address|tel|email|www|iban|swift|page|from|to', re.I)
    candidates = [l for l in lines[:15] if len(l)>3 and not re.match(r'^[\d\s€$.,:/\-]+$', l) and not skip.search(l)]
    if candidates: r['provider_name'] = candidates[0][:80]

    # Service
    for pat in [r'(?:description\s*of\s*(?:services?|goods?)|services?|description)[:\s]+(.+?)(?:\n|$)',
                r'(?:for|re:|subject)[:\s]+(.+?)(?:\n|$)']:
        m = re.search(pat, full, re.I)
        if m and len(m.group(1).strip()) > 3:
            r['service'] = m.group(1).strip()[:80]
            r['description'] = m.group(1).strip()
            break

    if not r['service'] and candidates and len(candidates) > 1:
        r['service'] = candidates[1][:80] if len(candidates)>1 else ''
        r['description'] = ' | '.join(candidates[1:4])

    return r

# ─────────────────────────────────────────
#  AUTH
# ─────────────────────────────────────────

@app.route('/')
def index():
    return redirect(url_for('dashboard') if 'uid' in session else url_for('login'))

@app.route('/login', methods=['GET','POST'])
def login():
    if request.method == 'POST':
        email = request.form.get('email','').strip()
        pw = request.form.get('password','')
        conn = get_db()
        u = conn.execute('SELECT u.*,r.name as role_name FROM users u LEFT JOIN roles r ON u.role_id=r.id WHERE u.email=? AND u.password=? AND u.is_active=1',
                        (email, hash_pw(pw))).fetchone()
        conn.close()
        if u:
            session.update({'uid': u['id'], 'uname': u['fullname'], 'urole': u['role_name']})
            return jsonify({'ok': True, 'redirect': url_for('dashboard')})
        return jsonify({'ok': False, 'error': 'Invalid email or password'})
    return render_template('login.html')

@app.route('/logout')
def logout():
    session.clear(); return redirect(url_for('login'))

# ─────────────────────────────────────────
#  DASHBOARD
# ─────────────────────────────────────────

@app.route('/dashboard')
@login_required
def dashboard():
    me = get_user()
    conn = get_db()
    stats = {
        'invoices': conn.execute('SELECT COUNT(*) FROM invoices').fetchone()[0],
        'total_spend': conn.execute('SELECT COALESCE(SUM(total_amount),0) FROM invoices').fetchone()[0],
        'companies': conn.execute('SELECT COUNT(*) FROM companies').fetchone()[0],
        'pending_requests': conn.execute("SELECT COUNT(*) FROM approval_requests WHERE status='pending'").fetchone()[0],
    }
    recent_invoices = conn.execute('''
        SELECT i.*,c.name as company_name,p.name as provider_name
        FROM invoices i LEFT JOIN companies c ON i.company_id=c.id
        LEFT JOIN providers p ON i.provider_id=p.id
        ORDER BY i.created_at DESC LIMIT 6
    ''').fetchall()
    my_requests = conn.execute('''
        SELECT r.*,f.name as flow_name FROM approval_requests r
        LEFT JOIN approval_flows f ON r.flow_id=f.id
        WHERE r.requester_id=? ORDER BY r.created_at DESC LIMIT 5
    ''', (me['id'],)).fetchall()
    pending_approvals = []
    if has_perm(me, 'approve_requests'):
        all_pending = conn.execute('''
            SELECT r.*,f.name as flow_name,f.steps,u.fullname as requester_name
            FROM approval_requests r
            LEFT JOIN approval_flows f ON r.flow_id=f.id
            LEFT JOIN users u ON r.requester_id=u.id
            WHERE r.status='pending'
        ''').fetchall()
        for req in all_pending:
            steps = json.loads(req['steps'] or '[]')
            if req['current_step'] < len(steps):
                step = steps[req['current_step']]
                if _can_act(me, step):
                    pending_approvals.append(req)
    conn.close()
    return render_template('dashboard.html', stats=stats, recent_invoices=recent_invoices,
                           my_requests=my_requests, pending_approvals=pending_approvals)

def _can_act(user, step):
    role_match = step.get('role') and user['role_name'] == step['role']
    user_match = step.get('user_id') and user['id'] == int(step['user_id'])
    return role_match or user_match

def notify(conn, user_id, type_, title, body, url):
    """Insert a notification for a user."""
    conn.execute('INSERT INTO notifications (user_id,type,title,body,url) VALUES (?,?,?,?,?)',
                 (user_id, type_, title, body, url))

def notify_approvers_for_step(conn, flow_steps, step_index, request_id, request_title):
    """Notify whoever needs to act on a given step."""
    if step_index >= len(flow_steps):
        return
    step = flow_steps[step_index]
    role = step.get('role','')
    user_id = step.get('user_id')
    url = f'/requests/{request_id}'
    title = f'Approval needed: {request_title}'
    body = f'Step {step_index+1}: {step.get("label","Your approval is required")}'
    if user_id:
        notify(conn, int(user_id), 'approval', title, body, url)
    elif role:
        users = conn.execute('''
            SELECT u.id FROM users u JOIN roles r ON u.role_id=r.id
            WHERE r.name=? AND u.is_active=1
        ''', (role,)).fetchall()
        for u in users:
            notify(conn, u['id'], 'approval', title, body, url)


    role_match = step.get('role') and user['role_name'] == step['role']
    user_match = step.get('user_id') and user['id'] == int(step['user_id'])
    return role_match or user_match

# ─────────────────────────────────────────
#  INVOICES
# ─────────────────────────────────────────

@app.route('/invoices')
@login_required
def invoices():
    me = get_user()
    conn = get_db()
    company_f = request.args.get('company','')
    search = request.args.get('search','')
    q = '''SELECT i.*,c.name as company_name,p.name as provider_name,u.fullname as uploader
           FROM invoices i LEFT JOIN companies c ON i.company_id=c.id
           LEFT JOIN providers p ON i.provider_id=p.id
           LEFT JOIN users u ON i.uploaded_by=u.id WHERE 1=1'''
    params = []
    if company_f: q += ' AND i.company_id=?'; params.append(company_f)
    if search: q += ' AND (i.invoice_number LIKE ? OR c.name LIKE ? OR i.service LIKE ? OR p.name LIKE ?)'; params.extend([f'%{search}%']*4)
    if not has_perm(me,'view_invoices'): q += ' AND i.uploaded_by=?'; params.append(me['id'])
    q += ' ORDER BY i.created_at DESC'
    inv = conn.execute(q, params).fetchall()
    companies = conn.execute('SELECT * FROM companies ORDER BY name').fetchall()
    conn.close()
    return render_template('invoices.html', invoices=inv, companies=companies,
                           company_f=company_f, search=search)

@app.route('/invoices/upload', methods=['GET','POST'])
@login_required
def upload_invoice():
    me = get_user()
    if request.method == 'POST':
        data = request.form
        file = request.files.get('invoice_file')
        fn, orig = save_file(file, UPLOAD_INVOICES)
        amount = float(data.get('amount') or 0)
        vat_rate = float(data.get('vat_rate') or 0)
        vat_amount = round(amount * vat_rate / 100, 2)
        fees = float(data.get('fees') or 0)
        total = float(data.get('total_amount') or 0) or round(amount + vat_amount + fees, 2)
        payment_card = data.get('payment_card', '').strip()
        # Handle provider
        provider_id = data.get('provider_id') or None
        provider_raw = data.get('provider_name_raw','')
        new_prov = data.get('new_provider','').strip()
        conn = get_db()
        if new_prov:
            conn.execute('INSERT OR IGNORE INTO providers (name) VALUES (?)', (new_prov,))
            conn.commit()
            provider_id = conn.execute('SELECT id FROM providers WHERE name=?',(new_prov,)).fetchone()['id']
        # Handle company
        company_id = data.get('company_id')
        new_comp = data.get('new_company','').strip()
        if new_comp:
            conn.execute('INSERT OR IGNORE INTO companies (name) VALUES (?)', (new_comp,))
            conn.commit()
            company_id = conn.execute('SELECT id FROM companies WHERE name=?',(new_comp,)).fetchone()['id']
        conn.execute('''INSERT INTO invoices
            (invoice_number,provider_id,provider_name_raw,company_id,service,description,
             amount,vat_rate,vat_amount,fees,total_amount,invoice_date,payment_card,file_path,file_name,ocr_raw,uploaded_by)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)''',
            (data.get('invoice_number'), provider_id, provider_raw,
             company_id, data.get('service'), data.get('description'),
             amount, vat_rate, vat_amount, fees, total, data.get('invoice_date'),
             payment_card, fn, orig, data.get('ocr_raw',''), me['id']))
        conn.commit(); conn.close()
        return jsonify({'ok': True})
    conn = get_db()
    companies = conn.execute('SELECT * FROM companies ORDER BY name').fetchall()
    providers = conn.execute('SELECT * FROM providers ORDER BY name').fetchall()
    conn.close()
    return render_template('upload_invoice.html', companies=companies, providers=providers)

@app.route('/invoices/ocr', methods=['POST'])
@login_required
def ocr_invoice():
    f = request.files.get('file')
    if not f: return jsonify({'error': 'No file'}), 400
    ext = f.filename.rsplit('.',1)[-1].lower()
    if ext not in ('pdf','png','jpg','jpeg'):
        return jsonify({'error': 'Use PDF, PNG or JPG'}), 400
    try:
        text = ocr_to_text(f.read(), ext)
        if not text.strip(): return jsonify({'error': 'Could not read text from file'}), 400
        data = parse_invoice(text)
        data['ocr_raw'] = text[:2000]
        return jsonify({'ok': True, 'data': data})
    except Exception as e:
        return jsonify({'error': str(e)}), 500

@app.route('/invoices/<int:iid>')
@login_required
def view_invoice(iid):
    conn = get_db()
    inv = conn.execute('''SELECT i.*,c.name as company_name,p.name as provider_name,u.fullname as uploader
        FROM invoices i LEFT JOIN companies c ON i.company_id=c.id
        LEFT JOIN providers p ON i.provider_id=p.id LEFT JOIN users u ON i.uploaded_by=u.id
        WHERE i.id=?''', (iid,)).fetchone()
    conn.close()
    if not inv: return redirect(url_for('invoices'))
    return render_template('view_invoice.html', inv=inv)

@app.route('/invoices/<int:iid>/delete', methods=['POST'])
@login_required
def delete_invoice(iid):
    me = get_user()
    if not has_perm(me,'delete_invoices'): return jsonify({'error':'Access denied'}),403
    conn = get_db()
    inv = conn.execute('SELECT * FROM invoices WHERE id=?',(iid,)).fetchone()
    if inv and inv['file_path']:
        fp = os.path.join(UPLOAD_INVOICES, inv['file_path'])
        if os.path.exists(fp): os.remove(fp)
    conn.execute('DELETE FROM invoices WHERE id=?',(iid,))
    conn.commit(); conn.close()
    return jsonify({'ok': True})

@app.route('/files/invoice/<filename>')
@login_required
def serve_invoice(filename):
    me = get_user()
    if not has_perm(me,'download_invoices') and not has_perm(me,'view_invoices'):
        return 'Access denied', 403
    return send_from_directory(UPLOAD_INVOICES, filename)

# ─────────────────────────────────────────
#  COMPANIES
# ─────────────────────────────────────────

@app.route('/companies')
@login_required
def companies():
    me = get_user()
    if not has_perm(me,'view_companies'): return redirect(url_for('dashboard'))
    conn = get_db()
    data = conn.execute('''
        SELECT c.*,COUNT(i.id) as inv_count,COALESCE(SUM(i.total_amount),0) as total_spend
        FROM companies c LEFT JOIN invoices i ON c.id=i.company_id
        GROUP BY c.id ORDER BY total_spend DESC
    ''').fetchall()
    conn.close()
    return render_template('companies.html', companies=data)

@app.route('/api/companies', methods=['POST'])
@login_required
def api_add_company():
    me = get_user()
    if not has_perm(me,'manage_companies'): return jsonify({'error':'Access denied'}),403
    name = request.json.get('name','').strip()
    desc = request.json.get('description','').strip()
    if not name: return jsonify({'error':'Name required'}),400
    conn = get_db()
    try:
        conn.execute('INSERT INTO companies (name,description) VALUES (?,?)',(name,desc))
        conn.commit()
        row = conn.execute('SELECT * FROM companies WHERE name=?',(name,)).fetchone()
        conn.close()
        return jsonify({'ok':True,'id':row['id'],'name':row['name']})
    except:
        conn.close(); return jsonify({'error':'Already exists'}),400

@app.route('/api/companies/<int:cid>', methods=['PUT','DELETE'])
@login_required
def api_company(cid):
    me = get_user()
    if not has_perm(me,'manage_companies'): return jsonify({'error':'Access denied'}),403
    conn = get_db()
    if request.method == 'DELETE':
        cnt = conn.execute('SELECT COUNT(*) FROM invoices WHERE company_id=?',(cid,)).fetchone()[0]
        if cnt: conn.close(); return jsonify({'error':'Has invoices'}),400
        conn.execute('DELETE FROM companies WHERE id=?',(cid,)); conn.commit(); conn.close()
        return jsonify({'ok':True})
    data = request.json
    conn.execute('UPDATE companies SET name=?,description=? WHERE id=?',(data['name'],data.get('description',''),cid))
    conn.commit(); conn.close()
    return jsonify({'ok':True})

# ─────────────────────────────────────────
#  PROVIDERS
# ─────────────────────────────────────────

@app.route('/providers')
@login_required
def providers():
    me = get_user()
    if not has_perm(me,'view_providers'): return redirect(url_for('dashboard'))
    conn = get_db()
    data = conn.execute('''
        SELECT p.*,COUNT(i.id) as inv_count,COALESCE(SUM(i.total_amount),0) as total_spend
        FROM providers p LEFT JOIN invoices i ON p.id=i.provider_id
        GROUP BY p.id ORDER BY total_spend DESC
    ''').fetchall()
    conn.close()
    return render_template('providers.html', providers=data)

@app.route('/api/providers', methods=['POST'])
@login_required
def api_add_provider():
    me = get_user()
    if not has_perm(me,'manage_providers'): return jsonify({'error':'Access denied'}),403
    name = request.json.get('name','').strip()
    desc = request.json.get('description','').strip()
    if not name: return jsonify({'error':'Name required'}),400
    conn = get_db()
    try:
        conn.execute('INSERT INTO providers (name,description) VALUES (?,?)',(name,desc))
        conn.commit()
        row = conn.execute('SELECT * FROM providers WHERE name=?',(name,)).fetchone()
        conn.close()
        return jsonify({'ok':True,'id':row['id'],'name':row['name']})
    except:
        conn.close(); return jsonify({'error':'Already exists'}),400

@app.route('/api/providers/<int:pid>', methods=['PUT','DELETE'])
@login_required
def api_provider(pid):
    me = get_user()
    if not has_perm(me,'manage_providers'): return jsonify({'error':'Access denied'}),403
    conn = get_db()
    if request.method == 'DELETE':
        conn.execute('UPDATE invoices SET provider_id=NULL WHERE provider_id=?',(pid,))
        conn.execute('DELETE FROM providers WHERE id=?',(pid,)); conn.commit(); conn.close()
        return jsonify({'ok':True})
    data = request.json
    conn.execute('UPDATE providers SET name=?,description=? WHERE id=?',(data['name'],data.get('description',''),pid))
    conn.commit(); conn.close()
    return jsonify({'ok':True})

# ─────────────────────────────────────────
#  REPORTS
# ─────────────────────────────────────────

@app.route('/reports')
@login_required
def reports():
    me = get_user()
    if not has_perm(me,'view_reports'): return redirect(url_for('dashboard'))
    conn = get_db()
    by_company = conn.execute('''
        SELECT c.name,COUNT(i.id) as cnt,
               COALESCE(SUM(i.amount),0) as net,
               COALESCE(SUM(i.vat_amount),0) as vat,
               COALESCE(SUM(i.total_amount),0) as total
        FROM invoices i JOIN companies c ON i.company_id=c.id
        GROUP BY c.id ORDER BY total DESC
    ''').fetchall()
    by_provider = conn.execute('''
        SELECT COALESCE(p.name, i.provider_name_raw, 'Unknown') as name,
               COUNT(i.id) as cnt, COALESCE(SUM(i.total_amount),0) as total
        FROM invoices i LEFT JOIN providers p ON i.provider_id=p.id
        GROUP BY COALESCE(p.name, i.provider_name_raw) ORDER BY total DESC LIMIT 10
    ''').fetchall()
    by_month = conn.execute('''
        SELECT strftime('%Y-%m', invoice_date) as month,
               COUNT(*) as cnt, SUM(total_amount) as total
        FROM invoices WHERE invoice_date IS NOT NULL
        GROUP BY month ORDER BY month DESC LIMIT 12
    ''').fetchall()
    totals = conn.execute('SELECT COUNT(*) as cnt,COALESCE(SUM(amount),0) as net,COALESCE(SUM(vat_amount),0) as vat,COALESCE(SUM(total_amount),0) as total FROM invoices').fetchone()
    conn.close()
    return render_template('reports.html', by_company=by_company, by_provider=by_provider,
                           by_month=by_month, totals=totals)

# ─────────────────────────────────────────
#  APPROVAL FLOWS
# ─────────────────────────────────────────

@app.route('/flows')
@login_required
def flows():
    me = get_user()
    if not has_perm(me,'manage_flows'): return redirect(url_for('dashboard'))
    conn = get_db()
    roles = conn.execute('SELECT * FROM roles ORDER BY name').fetchall()
    users = conn.execute('SELECT id,fullname,department FROM users WHERE is_active=1 ORDER BY fullname').fetchall()
    flows_list = conn.execute('''SELECT f.*,COUNT(r.id) as req_count FROM approval_flows f
        LEFT JOIN approval_requests r ON f.id=r.flow_id GROUP BY f.id ORDER BY f.name''').fetchall()
    conn.close()
    return render_template('flows.html', flows=flows_list, roles=roles, users=users)

@app.route('/api/flows', methods=['POST'])
@login_required
def api_add_flow():
    me = get_user()
    if not has_perm(me,'manage_flows'): return jsonify({'error':'Access denied'}),403
    data = request.json
    conn = get_db()
    try:
        conn.execute('INSERT INTO approval_flows (name,description,category,amount_threshold,steps) VALUES (?,?,?,?,?)',
                    (data['name'],data.get('description',''),data.get('category',''),
                     data.get('amount_threshold',0), json.dumps(data.get('steps',[]))))
        conn.commit()
        row = conn.execute('SELECT * FROM approval_flows WHERE name=?',(data['name'],)).fetchone()
        conn.close()
        return jsonify({'ok':True,'id':row['id']})
    except:
        conn.close(); return jsonify({'error':'Name already exists'}),400

@app.route('/api/flows/<int:fid>', methods=['PUT','DELETE'])
@login_required
def api_flow(fid):
    me = get_user()
    if not has_perm(me,'manage_flows'): return jsonify({'error':'Access denied'}),403
    conn = get_db()
    if request.method == 'DELETE':
        conn.execute('DELETE FROM approval_flows WHERE id=?',(fid,)); conn.commit(); conn.close()
        return jsonify({'ok':True})
    data = request.json
    conn.execute('UPDATE approval_flows SET name=?,description=?,category=?,amount_threshold=?,steps=?,is_active=? WHERE id=?',
                (data['name'],data.get('description',''),data.get('category',''),
                 data.get('amount_threshold',0),json.dumps(data.get('steps',[])),
                 data.get('is_active',1),fid))
    conn.commit(); conn.close()
    return jsonify({'ok':True})

# ─────────────────────────────────────────
#  APPROVAL REQUESTS
# ─────────────────────────────────────────

@app.route('/requests')
@login_required
def req_list():
    me = get_user()
    conn = get_db()
    if has_perm(me,'approve_requests'):
        reqs = conn.execute('''SELECT r.*,f.name as flow_name,u.fullname as requester_name
            FROM approval_requests r LEFT JOIN approval_flows f ON r.flow_id=f.id
            LEFT JOIN users u ON r.requester_id=u.id ORDER BY r.created_at DESC''').fetchall()
    else:
        reqs = conn.execute('''SELECT r.*,f.name as flow_name,u.fullname as requester_name
            FROM approval_requests r LEFT JOIN approval_flows f ON r.flow_id=f.id
            LEFT JOIN users u ON r.requester_id=u.id
            WHERE r.requester_id=? ORDER BY r.created_at DESC''',(me['id'],)).fetchall()
    flows_list = conn.execute('SELECT * FROM approval_flows WHERE is_active=1 ORDER BY name').fetchall()
    conn.close()
    return render_template('requests.html', requests=reqs, flows=flows_list)

@app.route('/requests/new', methods=['GET','POST'])
@login_required
def new_request():
    me = get_user()
    if not has_perm(me,'create_requests'): return redirect(url_for('req_list'))
    if request.method == 'POST':
        data = request.form
        file = request.files.get('invoice_file')
        fn, orig = save_file(file, UPLOAD_REQUESTS)
        conn = get_db()
        conn.execute('''INSERT INTO approval_requests
            (title,description,category,amount,flow_id,requester_id,invoice_path,invoice_name)
            VALUES (?,?,?,?,?,?,?,?)''',
            (data['title'],data.get('description',''),data.get('category',''),
             float(data.get('amount',0)), data.get('flow_id') or None,
             me['id'], fn, orig))
        conn.commit()
        # Get new request id and notify first step approvers
        req_id = conn.execute('SELECT last_insert_rowid()').fetchone()[0]
        flow_id = data.get('flow_id')
        if flow_id:
            flow = conn.execute('SELECT steps FROM approval_flows WHERE id=?',(flow_id,)).fetchone()
            if flow:
                steps = json.loads(flow['steps'] or '[]')
                notify_approvers_for_step(conn, steps, 0, req_id, data['title'])
                conn.commit()
        conn.close()
        return jsonify({'ok':True})
    conn = get_db()
    flows_list = conn.execute('SELECT * FROM approval_flows WHERE is_active=1 ORDER BY name').fetchall()
    conn.close()
    return render_template('new_request.html', flows=flows_list)

@app.route('/requests/<int:rid>')
@login_required
def view_request(rid):
    me = get_user()
    conn = get_db()
    req = conn.execute('''SELECT r.*,f.name as flow_name,f.steps,u.fullname as requester_name
        FROM approval_requests r LEFT JOIN approval_flows f ON r.flow_id=f.id
        LEFT JOIN users u ON r.requester_id=u.id WHERE r.id=?''',(rid,)).fetchone()
    if not req: conn.close(); return redirect(url_for('req_list'))
    actions = conn.execute('''SELECT a.*,u.fullname as actor_name FROM approval_actions a
        LEFT JOIN users u ON a.actor_id=u.id WHERE a.request_id=? ORDER BY a.created_at''',(rid,)).fetchall()
    conn.close()
    steps = json.loads(req['steps'] or '[]')
    can_act = False
    if req['status'] == 'pending' and req['current_step'] < len(steps):
        can_act = _can_act(me, steps[req['current_step']])
    return render_template('view_request.html', req=req, actions=actions, steps=steps, can_act=can_act)

@app.route('/requests/<int:rid>/action', methods=['POST'])
@login_required
def request_action(rid):
    me = get_user()
    data = request.form
    action = data.get('action')
    comment = data.get('comment','')
    conn = get_db()
    req = conn.execute('''SELECT r.*,f.steps,u.fullname as requester_name,r.requester_id
        FROM approval_requests r LEFT JOIN approval_flows f ON r.flow_id=f.id
        LEFT JOIN users u ON r.requester_id=u.id WHERE r.id=?''',(rid,)).fetchone()
    if not req: conn.close(); return jsonify({'error':'Not found'}),404
    steps = json.loads(req['steps'] or '[]')
    if not _can_act(me, steps[req['current_step']] if req['current_step']<len(steps) else {}):
        conn.close(); return jsonify({'error':'Not your turn'}),403
    conn.execute('INSERT INTO approval_actions (request_id,step_index,actor_id,action,comment) VALUES (?,?,?,?,?)',
                (rid, req['current_step'], me['id'], action, comment))
    req_url = f'/requests/{rid}'
    if action == 'reject':
        conn.execute("UPDATE approval_requests SET status='rejected',updated_at=CURRENT_TIMESTAMP WHERE id=?",(rid,))
        # Notify requester of rejection
        notify(conn, req['requester_id'], 'info',
               f'Request rejected: {req["title"]}',
               f'Rejected by {me["fullname"]}' + (f' — {comment}' if comment else ''),
               req_url)
    elif action == 'approve':
        next_step = req['current_step'] + 1
        if next_step >= len(steps):
            conn.execute("UPDATE approval_requests SET status='approved',current_step=?,updated_at=CURRENT_TIMESTAMP WHERE id=?",(next_step,rid))
            # Notify requester of full approval
            notify(conn, req['requester_id'], 'approval',
                   f'Request approved: {req["title"]}',
                   f'Fully approved by {me["fullname"]}',
                   req_url)
        else:
            conn.execute("UPDATE approval_requests SET current_step=?,updated_at=CURRENT_TIMESTAMP WHERE id=?",(next_step,rid))
            # Notify next step approvers
            notify_approvers_for_step(conn, steps, next_step, rid, req['title'])
    # Upload invoice on approval
    file = request.files.get('invoice_file')
    if file and file.filename:
        fn, orig = save_file(file, UPLOAD_REQUESTS)
        if fn: conn.execute('UPDATE approval_requests SET invoice_path=?,invoice_name=? WHERE id=?',(fn,orig,rid))
    conn.commit(); conn.close()
    return jsonify({'ok':True})

@app.route('/files/request/<filename>')
@login_required
def serve_request_file(filename):
    return send_from_directory(UPLOAD_REQUESTS, filename)

# ─────────────────────────────────────────
#  NOTIFICATIONS API
# ─────────────────────────────────────────

@app.route('/api/notifications')
@login_required
def api_notifications():
    me = get_user()
    conn = get_db()
    notifs = conn.execute('''
        SELECT * FROM notifications WHERE user_id=?
        ORDER BY created_at DESC LIMIT 20
    ''', (me['id'],)).fetchall()
    conn.close()
    def fmt_time(ts):
        try:
            dt = datetime.strptime(ts[:19], '%Y-%m-%d %H:%M:%S')
            diff = datetime.utcnow() - dt
            if diff.seconds < 60: return 'Just now'
            if diff.seconds < 3600: return f'{diff.seconds//60}m ago'
            if diff.days == 0: return f'{diff.seconds//3600}h ago'
            return dt.strftime('%d %b')
        except: return ts[:10]
    result = [{
        'id': n['id'], 'type': n['type'], 'title': n['title'],
        'body': n['body'] or '', 'url': n['url'] or '/requests',
        'read': bool(n['is_read']), 'time': fmt_time(n['created_at'])
    } for n in notifs]
    return jsonify({'notifications': result})

@app.route('/api/notifications/<int:nid>/read', methods=['POST'])
@login_required
def api_notif_read(nid):
    me = get_user()
    conn = get_db()
    conn.execute('UPDATE notifications SET is_read=1 WHERE id=? AND user_id=?', (nid, me['id']))
    conn.commit(); conn.close()
    return jsonify({'ok': True})

@app.route('/api/notifications/read-all', methods=['POST'])
@login_required
def api_notif_read_all():
    me = get_user()
    conn = get_db()
    conn.execute('UPDATE notifications SET is_read=1 WHERE user_id=?', (me['id'],))
    conn.commit(); conn.close()
    return jsonify({'ok': True})



@app.route('/users')
@login_required
def users():
    me = get_user()
    if not has_perm(me,'manage_users'): return redirect(url_for('dashboard'))
    conn = get_db()
    users_list = conn.execute('SELECT u.*,r.name as role_name FROM users u LEFT JOIN roles r ON u.role_id=r.id ORDER BY u.created_at DESC').fetchall()
    roles = conn.execute('SELECT * FROM roles ORDER BY name').fetchall()
    conn.close()
    return render_template('users.html', users=users_list, roles=roles)

@app.route('/api/users', methods=['POST'])
@login_required
def api_add_user():
    me = get_user()
    if not has_perm(me,'manage_users'): return jsonify({'error':'Access denied'}),403
    d = request.json
    conn = get_db()
    try:
        conn.execute('INSERT INTO users (fullname,email,password,role_id,department) VALUES (?,?,?,?,?)',
                    (d['fullname'],d['email'],hash_pw(d['password']),d['role_id'],d.get('department','')))
        conn.commit(); conn.close(); return jsonify({'ok':True})
    except:
        conn.close(); return jsonify({'error':'Email exists'}),400

@app.route('/api/users/<int:uid>', methods=['PUT','DELETE'])
@login_required
def api_user(uid):
    me = get_user()
    if not has_perm(me,'manage_users'): return jsonify({'error':'Access denied'}),403
    conn = get_db()
    if request.method == 'DELETE':
        if uid == session['uid']: conn.close(); return jsonify({'error':'Cannot delete yourself'}),400
        conn.execute('UPDATE users SET is_active=0 WHERE id=?',(uid,)); conn.commit(); conn.close()
        return jsonify({'ok':True})
    d = request.json
    if d.get('password'):
        conn.execute('UPDATE users SET fullname=?,email=?,role_id=?,department=?,password=?,is_active=? WHERE id=?',
                    (d['fullname'],d['email'],d['role_id'],d.get('department',''),hash_pw(d['password']),d.get('is_active',1),uid))
    else:
        conn.execute('UPDATE users SET fullname=?,email=?,role_id=?,department=?,is_active=? WHERE id=?',
                    (d['fullname'],d['email'],d['role_id'],d.get('department',''),d.get('is_active',1),uid))
    conn.commit(); conn.close(); return jsonify({'ok':True})

@app.route('/roles')
@login_required
def roles():
    me = get_user()
    if not has_perm(me,'manage_roles'): return redirect(url_for('dashboard'))
    conn = get_db()
    roles_list = conn.execute('''SELECT r.*,COUNT(u.id) as user_count FROM roles r
        LEFT JOIN users u ON r.id=u.role_id AND u.is_active=1 GROUP BY r.id ORDER BY r.name''').fetchall()
    conn.close()
    return render_template('roles.html', roles=roles_list)

@app.route('/api/roles', methods=['POST'])
@login_required
def api_add_role():
    me = get_user()
    if not has_perm(me,'manage_roles'): return jsonify({'error':'Access denied'}),403
    d = request.json
    conn = get_db()
    try:
        conn.execute('INSERT INTO roles (name,description,permissions) VALUES (?,?,?)',
                    (d['name'],d.get('description',''),json.dumps(d.get('permissions',{}))))
        conn.commit(); conn.close(); return jsonify({'ok':True})
    except:
        conn.close(); return jsonify({'error':'Name exists'}),400

@app.route('/api/roles/<int:rid>', methods=['PUT','DELETE'])
@login_required
def api_role(rid):
    me = get_user()
    if not has_perm(me,'manage_roles'): return jsonify({'error':'Access denied'}),403
    conn = get_db()
    if request.method == 'DELETE':
        r = conn.execute('SELECT * FROM roles WHERE id=?',(rid,)).fetchone()
        if r and r['is_system']: conn.close(); return jsonify({'error':'Cannot delete system role'}),400
        conn.execute('DELETE FROM roles WHERE id=?',(rid,)); conn.commit(); conn.close()
        return jsonify({'ok':True})
    d = request.json
    conn.execute('UPDATE roles SET name=?,description=?,permissions=? WHERE id=? AND is_system=0',
                (d['name'],d.get('description',''),json.dumps(d.get('permissions',{})),rid))
    conn.commit(); conn.close(); return jsonify({'ok':True})

@app.route('/api/change-password', methods=['POST'])
@login_required
def change_password():
    me = get_user()
    data = request.json
    conn = get_db()
    user = conn.execute('SELECT * FROM users WHERE id=?', (me['id'],)).fetchone()
    if user['password'] != hash_pw(data.get('current','')):
        conn.close()
        return jsonify({'error': 'Current password is incorrect'}), 400
    new_pw = data.get('new_password','')
    if len(new_pw) < 6:
        conn.close()
        return jsonify({'error': 'Password must be at least 6 characters'}), 400
    conn.execute('UPDATE users SET password=? WHERE id=?', (hash_pw(new_pw), me['id']))
    conn.commit(); conn.close()
    return jsonify({'ok': True})

if __name__ == '__main__':
    init_db()
    app.run(host='0.0.0.0', port=5001, debug=False)

# Add enumerate to Jinja
app.jinja_env.globals['enumerate'] = enumerate

def pending_count():
    if 'uid' not in session: return 0
    conn = get_db()
    cnt = conn.execute("SELECT COUNT(*) FROM approval_requests WHERE status='pending'").fetchone()[0]
    conn.close()
    return cnt

app.jinja_env.globals['pending_count'] = pending_count
