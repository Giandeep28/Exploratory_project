import { useCallback, useEffect, useMemo, useState } from 'react';
import BillingInvoice from './components/BillingInvoice';

const API = (import.meta.env.VITE_API_BASE_URL || '/api').replace(/\/$/, '');
const MENU = [
  ['Overview', '⌂'], ['Inventory', '▦'], ['Receive stock', '+'],
  ['Billing', '▤'], /* ['Customers', '☺'], */ ['Import data', '⇧'], /* ['Suppliers', '♙'], */
  ['Reports', '◫'], /* ['Calendar', '◷'], ['Forecast', '↗'], */ ['Settings', '⚙'],
];
const PAGE_PATHS = {
  Overview: '/overview',
  Inventory: '/inventory',
  'Receive stock': '/receive-stock',
  Billing: '/billing',
  // Customers: '/customers',
  'Import data': '/import-data',
  // Suppliers: '/suppliers',
  Reports: '/reports',
  // Calendar: '/calendar',
  // Forecast: '/forecast',
  Settings: '/settings',
  Profile: '/profile',
};
const PATH_TO_PAGE = Object.fromEntries(Object.entries(PAGE_PATHS).map(([k, v]) => [v, k]));
function pageFromLocation() {
  const path = (typeof window !== 'undefined' ? window.location.pathname : '/').toLowerCase().replace(/\/+$/, '') || '/';
  return PATH_TO_PAGE[path] || 'Overview';
}
const emptyMedicine = { name: '', brand_name: '', generic_salt: '', power_or_volume: '', category: '', schedule_type: 'OTC', barcode: '', company: '', price: '', threshold_qty: 10 };
const emptyBatch = { medicine_id: '', batch_no: '', manufacturing_date: '', expiry_date: '', quantity: 1, supplier_id: '', hsn: '', o_mrp: '', mrp: '', purchase_rate: '', rate: '', sgst_percent: 0, cgst_percent: 0, shelf_section: '' };

async function request(path, options = {}) {
  const headers = { ...(options.body instanceof FormData ? {} : { 'Content-Type': 'application/json' }),
    ...options.headers };
  const response = await fetch(`${API}${path}`, { credentials: 'include', ...options, headers });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    const detail = body.detail || `Request failed (${response.status})`;
    throw Object.assign(new Error(typeof detail === 'string' ? detail : JSON.stringify(detail)), { status: response.status });
  }
  return response.status === 204 ? null : response.json();
}

async function requestWithTotal(path, options = {}) {
  const headers = { ...(options.body instanceof FormData ? {} : { 'Content-Type': 'application/json' }),
    ...options.headers };
  const response = await fetch(`${API}${path}`, { credentials: 'include', ...options, headers });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    const detail = body.detail || `Request failed (${response.status})`;
    throw Object.assign(new Error(typeof detail === 'string' ? detail : JSON.stringify(detail)), { status: response.status });
  }
  const data = await response.json();
  const totalHeader = response.headers.get('X-Total-Count');
  return { data, total: totalHeader !== null ? Number(totalHeader) : data.length };
}

function money(value) {
  return new Intl.NumberFormat('en-IN', { style: 'currency', currency: 'INR', maximumFractionDigits: 0 }).format(value || 0);
}

function App() {
  const [page, setPageState] = useState(pageFromLocation);
  const setPage = useCallback((nextPage) => {
    setPageState(nextPage);
    const targetPath = PAGE_PATHS[nextPage] || '/overview';
    if (typeof window !== 'undefined' && window.location.pathname !== targetPath) {
      window.history.pushState({ page: nextPage }, '', targetPath);
    }
  }, []);
  useEffect(() => {
    const onPop = () => setPageState(pageFromLocation());
    window.addEventListener('popstate', onPop);
    return () => window.removeEventListener('popstate', onPop);
  }, []);
  const [authReady, setAuthReady] = useState(false);
  const [authConfig, setAuthConfig] = useState({
    needs_setup: false, app_env: 'development', has_admin: false, can_register: false, requires_setup_key: false,
  });
  const [username, setUsername] = useState('');
  const [loginError, setLoginError] = useState('');
  const [loginMessage, setLoginMessage] = useState('');
  const [loginBusy, setLoginBusy] = useState(false);
  const [connected, setConnected] = useState(false);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [notice, setNotice] = useState('');
  const [summary, setSummary] = useState(null);
  const [attention, setAttention] = useState({ near_expiry: [], expired: [] });
  const [stock, setStock] = useState([]);
  const [batches, setBatches] = useState([]);
  const [stockMovements, setStockMovements] = useState([]);
  const [medicines, setMedicines] = useState([]);
  const [suppliers, setSuppliers] = useState([]);
  const [account, setAccount] = useState(null);
  const [managedUsers, setManagedUsers] = useState([]);
  const [storeSettings, setStoreSettings] = useState(null);
  const [notifSummary, setNotifSummary] = useState({ unread_count: 0, expired_batches: 0, near_expiry_batches: 0, alerts: [] });
  const [notifOpen, setNotifOpen] = useState(false);
  const [categories, setCategories] = useState([]);
  const [topMedicines, setTopMedicines] = useState([]);
  const [medicineForm, setMedicineForm] = useState(emptyMedicine);
  const [editingMedicineId, setEditingMedicineId] = useState(null);
  const [batchForm, setBatchForm] = useState(emptyBatch);
  const [editingBatchId, setEditingBatchId] = useState(null);
  const [supplierName, setSupplierName] = useState('');
  const [supplierPhone, setSupplierPhone] = useState('');
  const [importFile, setImportFile] = useState(null);
  const [importPreview, setImportPreview] = useState(null);
  const [importResult, setImportResult] = useState(null);
  const [importBusy, setImportBusy] = useState(false);
  const [calendarToday, setCalendarToday] = useState(() => new Date());
  const [calendarMonth, setCalendarMonth] = useState(() => {
    const now = new Date();
    return new Date(now.getFullYear(), now.getMonth(), 1);
  });
  const [calendarSelected, setCalendarSelected] = useState(() => new Date());
  const [calendarEvents, setCalendarEvents] = useState([]);
  const [forecastId, setForecastId] = useState('');
  const [forecastData, setForecastData] = useState(null);
  const sessionExpiry = useMemo(() => (
    account?.expires_at ? new Date(account.expires_at * 1000) : null
  ), [account]);

  const call = useCallback((path, options) => request(path, options), []);

  useEffect(() => {
    let active = true;
    (async () => {
      try {
        const [setup, profile] = await Promise.all([
          request('/auth/setup-status').catch(() => ({ needs_setup: false, can_register: false })),
          request('/auth/me').catch(() => null),
        ]);
        if (!active) return;
        if (setup) setAuthConfig(setup);
        if (profile) {
          setAccount(profile);
          setUsername(profile.username);
        }
      } finally {
        if (active) setAuthReady(true);
      }
    })();
    return () => { active = false; };
  }, []);

  const isSignedIn = Boolean(account);
  const refresh = useCallback(async () => {
    if (!isSignedIn) return;
    setBusy(true); setError('');
    try {
      const [s, attentionRows, inv, meds, sups, lots, movements, profile, cfg, notif, cats, topMeds] = await Promise.all([
        call('/dashboard/summary'), call('/dashboard/attention'), call('/stock?limit=2000'), call('/medicines?limit=2000'),
        call('/suppliers?limit=2000'), call('/batches?limit=2000'), call('/stock/movements?limit=50'), call('/auth/me'),
        call('/settings').catch(() => null),
        call('/notifications/summary').catch(() => ({ unread_count: 0, expired_batches: 0, near_expiry_batches: 0, alerts: [] })),
        call('/stock/categories').catch(() => []),
        call('/reports/top-medicines').catch(() => []),
      ]);
      setSummary(s); setAttention(attentionRows); setStock(inv); setMedicines(meds); setSuppliers(sups);
      setBatches(lots); setStockMovements(movements); setAccount(profile); setUsername(profile.username);
      if (cfg) setStoreSettings(cfg);
      if (notif) setNotifSummary(notif);
      if (Array.isArray(cats)) setCategories(cats);
      if (Array.isArray(topMeds)) setTopMedicines(topMeds);
      setManagedUsers(profile.role === 'admin' && page === 'Profile' ? await call('/auth/users') : []);
      setConnected(true);
    } catch (e) {
      setConnected(false); setError(e.message);
      if (e.status === 401) { setAccount(null); setUsername(''); }
    }
    finally { setBusy(false); }
  }, [call, isSignedIn, page]);

  const calendarMonthParam = `${calendarMonth.getFullYear()}-${String(calendarMonth.getMonth() + 1).padStart(2, '0')}`;
  const loadCalendar = useCallback(async () => {
    if (!isSignedIn) return;
    try {
      setCalendarEvents(await call(`/calendar/events?month=${calendarMonthParam}`));
    } catch (e) {
      setError(e.message);
    }
  }, [call, isSignedIn, calendarMonthParam]);

  useEffect(() => { refresh(); }, [refresh]);
  useEffect(() => {
    if (isSignedIn && page === 'Calendar') loadCalendar();
  }, [isSignedIn, page, loadCalendar]);
  useEffect(() => {
    const timer = setInterval(() => setCalendarToday(new Date()), 60000);
    return () => clearInterval(timer);
  }, []);
  useEffect(() => {
    if (!notice) return undefined;
    const timer = setTimeout(() => setNotice(''), 3500);
    return () => clearTimeout(timer);
  }, [notice]);

  async function refreshAuthStatus() {
    const setup = await request('/auth/setup-status').catch(() => null);
    if (setup) setAuthConfig(setup);
  }

  async function submitRegister(event, user, password, keyCode) {
    event.preventDefault();
    setLoginBusy(true); setLoginError('');
    try {
      await request('/auth/register', {
        method: 'POST',
        body: JSON.stringify({ username: user, password, setup_key: keyCode || '', registration_key: keyCode || '' }),
      });
      const [profile, setup] = await Promise.all([request('/auth/me'), request('/auth/setup-status').catch(() => null)]);
      if (setup) setAuthConfig(setup);
      setAccount(profile); setUsername(profile.username); setPage('Overview'); setLoginMessage('');
    } catch (e) { setLoginError(e.message); }
    finally { setLoginBusy(false); }
  }

  async function submitLogin(event, user, password, rememberMe) {
    event.preventDefault();
    setLoginBusy(true); setLoginError('');
    try {
      await request('/auth/login', { method: 'POST', body: JSON.stringify({ username: user, password, remember_me: rememberMe }) });
      const profile = await request('/auth/me');
      setAccount(profile); setUsername(profile.username); setPage('Overview'); setLoginMessage('');
    } catch (e) { setLoginError(e.message); }
    finally { setLoginBusy(false); }
  }

  function logout() {
    if (isSignedIn) request('/auth/logout', { method: 'POST' }).catch(() => {});
    setAccount(null); setUsername(''); setManagedUsers([]); setConnected(false); setSummary(null); setStock([]); setMedicines([]);
    setCalendarEvents([]); setForecastData(null); setForecastId('');
    refreshAuthStatus();
  }

  async function loadForecast() {
    if (!forecastId) return;
    setError('');
    try {
      setForecastData(await call(`/forecast/${forecastId}`));
    } catch (e) {
      setError(e.message);
    }
  }

  async function updateAdminCredentials(values) {
    await call('/auth/me/credentials', { method: 'PATCH', body: JSON.stringify(values) });
    setAccount(null); setUsername('');
    setLoginMessage('Admin credentials updated. Sign in with the updated account.');
  }

  async function updateOwnPassword(values) {
    await call('/auth/me/password', { method: 'PATCH', body: JSON.stringify(values) });
    setAccount(null); setUsername('');
    setLoginMessage('Password updated. Sign in with your new password.');
  }

  async function createStaffAccount(values) {
    const created = await call('/auth/users', { method: 'POST', body: JSON.stringify(values) });
    setNotice(`User account ${created.username} created`);
    await refresh();
  }

  async function updateStaffAccount(userId, values, message) {
    await call(`/auth/users/${userId}`, { method: 'PATCH', body: JSON.stringify(values) });
    setNotice(message);
    await refresh();
  }

  async function run(action, success) {
    setError('');
    try { await action(); if (success) setNotice(success); await refresh(); }
    catch (e) { setError(e.message); }
  }

  async function saveMedicine(event) {
    event.preventDefault();
    const editing = editingMedicineId !== null;
    await run(async () => {
      await call(editing ? `/medicines/${editingMedicineId}` : '/medicines', { method: editing ? 'PATCH' : 'POST', body: JSON.stringify({ ...medicineForm,
        barcode: medicineForm.barcode || null, brand_name: medicineForm.brand_name || null,
        generic_salt: medicineForm.generic_salt || null, power_or_volume: medicineForm.power_or_volume || null,
        category: medicineForm.category || null, schedule_type: medicineForm.schedule_type || 'OTC',
        price: Number(medicineForm.price), threshold_qty: Number(medicineForm.threshold_qty) }) });
      setMedicineForm(emptyMedicine);
      setEditingMedicineId(null);
    }, editing ? 'Medicine updated' : 'Medicine added');
  }

  function editMedicine(medicine) {
    setMedicineForm({ name: medicine.name, brand_name: medicine.brand_name || '', generic_salt: medicine.generic_salt || '',
      power_or_volume: medicine.power_or_volume || '', category: medicine.category || '', schedule_type: medicine.schedule_type || 'OTC',
      barcode: medicine.barcode || '', company: medicine.company || '',
      price: String(medicine.price), threshold_qty: medicine.threshold_qty });
    setEditingMedicineId(medicine.id);
    setError('');
  }

  async function deleteRecord(path, label) {
    if (!window.confirm(`Delete this ${label}? This action cannot be undone.`)) return;
    await run(() => call(path, { method: 'DELETE' }), `${label} deleted`);
  }

  async function updateThreshold(id, value) {
    await run(() => call(`/medicines/${id}/threshold?threshold_qty=${Number(value)}`, { method: 'PATCH' }), 'Threshold updated');
  }

  async function receiveBatch(event) {
    event.preventDefault();
    const editing = editingBatchId !== null;
    await run(async () => {
      const payload = {
        ...batchForm,
        medicine_id: Number(batchForm.medicine_id),
        supplier_id: batchForm.supplier_id ? Number(batchForm.supplier_id) : null,
        manufacturing_date: batchForm.manufacturing_date || null,
        hsn: batchForm.hsn || null,
        o_mrp: batchForm.o_mrp === '' ? null : Number(batchForm.o_mrp),
        mrp: batchForm.mrp === '' ? null : Number(batchForm.mrp),
        purchase_rate: batchForm.purchase_rate === '' ? null : Number(batchForm.purchase_rate),
        rate: batchForm.rate === '' ? null : Number(batchForm.rate),
        sgst_percent: Number(batchForm.sgst_percent || 0),
        cgst_percent: Number(batchForm.cgst_percent || 0),
        shelf_section: batchForm.shelf_section || null,
      };
      if (editing) {
        delete payload.medicine_id;
        delete payload.quantity;
        await call(`/batches/${editingBatchId}`, { method: 'PATCH', body: JSON.stringify(payload) });
        setEditingBatchId(null);
      } else {
        payload.quantity = Number(batchForm.quantity);
        await call('/batches', { method: 'POST', body: JSON.stringify(payload) });
      }
      setBatchForm(emptyBatch);
    }, editing ? 'Batch details updated' : 'Stock received');
  }

  function editBatch(batch) {
    setBatchForm({
      medicine_id: String(batch.medicine_id),
      batch_no: batch.batch_no || '',
      manufacturing_date: batch.manufacturing_date || '',
      expiry_date: batch.expiry_date || '',
      quantity: batch.quantity,
      supplier_id: batch.supplier_id ? String(batch.supplier_id) : '',
      hsn: batch.hsn || '',
      o_mrp: batch.o_mrp ?? '',
      mrp: batch.mrp ?? '',
      purchase_rate: batch.purchase_rate ?? '',
      rate: batch.rate ?? '',
      sgst_percent: batch.sgst_percent ?? 0,
      cgst_percent: batch.cgst_percent ?? 0,
      shelf_section: batch.shelf_section || '',
    });
    setEditingBatchId(batch.id);
    setError('');
  }

  async function dismissNotification(id) {
    await run(() => call(`/billing/notifications/${id}/read`, { method: 'PATCH' }), 'Alert dismissed');
  }

  async function addToExistingBatch(batchId, quantity) {
    await run(() => call(`/batches/${batchId}/receive?quantity=${Number(quantity)}`, { method: 'POST' }), 'Stock quantity added');
  }

  async function adjustBatch(batchId, quantityDelta, reason) {
    await run(() => call(`/batches/${batchId}/adjust`, { method: 'POST', body: JSON.stringify({ quantity_delta: Number(quantityDelta), reason }) }), 'Stock adjustment recorded');
  }

  async function previewImport() {
    if (!importFile || importBusy) return;
    setError('');
    setImportResult(null);
    setImportBusy(true);
    try {
      const form = new FormData(); form.append('file', importFile);
      setImportPreview(await call('/imports/preview', { method: 'POST', body: form }));
    } catch (e) {
      setError(e.message);
    } finally {
      setImportBusy(false);
    }
  }

  async function autoImport(options = {}) {
    if (!importFile || importBusy) return;
    setImportBusy(true);
    try {
      await run(async () => {
        const form = new FormData();
        form.append('file', importFile);
        if (options.supplierId) form.append('supplier_id', String(options.supplierId));
        if (options.duplicateMode) form.append('duplicate_mode', options.duplicateMode);
        if (options.forceReimport) form.append('force_reimport', 'true');
        const result = await call('/imports/auto', { method: 'POST', body: form });
        setImportResult(result);
        setImportPreview(null);
        setImportFile(null);
        const touched = result.batches_created + result.batches_updated;
        setNotice(`Auto-imported ${result.items?.length || touched} item(s) via ${result.extractor_used.replace('_', ' ')}`);
      });
    } finally {
      setImportBusy(false);
    }
  }

  async function downloadTemplate() {
    try {
      const response = await fetch(`${API}/imports/template`, { credentials: 'include' });
      if (!response.ok) throw new Error('Could not download the CSV template. Check your session and backend connection.');
      const url = URL.createObjectURL(await response.blob());
      const link = document.createElement('a'); link.href = url; link.download = 'medicine_import_template.csv'; link.click();
      URL.revokeObjectURL(url);
    } catch (e) { setError(e.message); }
  }

  async function commitImport(reviewedRows = null, options = {}) {
    if (!importFile || importBusy) return;
    setImportBusy(true);
    try {
      await run(async () => {
        const form = new FormData(); form.append('file', importFile);
        if (Array.isArray(reviewedRows)) form.append('reviewed_rows', JSON.stringify(reviewedRows));
        if (options.supplierId) form.append('supplier_id', String(options.supplierId));
        if (options.duplicateMode) form.append('duplicate_mode', options.duplicateMode);
        const result = await call('/imports/commit', { method: 'POST', body: form });
        setImportPreview(null); setImportFile(null);
        setNotice(`Imported ${result.medicines_created} medicine${result.medicines_created === 1 ? '' : 's'} and ${result.batches_created} batch${result.batches_created === 1 ? '' : 'es'}`);
      });
    } finally {
      setImportBusy(false);
    }
  }

  async function addSupplier(event) {
    event.preventDefault();
    await run(async () => {
      await call('/suppliers', { method: 'POST', body: JSON.stringify({ name: supplierName, phone: supplierPhone || null, email: null }) });
      setSupplierName(''); setSupplierPhone('');
    }, 'Supplier saved');
  }

  if (!authReady) return <div className="login-screen"><section className="login-card"><span className="eyebrow">SHAYAM MEDICAL STORE</span><h2>Checking session…</h2></section></div>;
  if (!isSignedIn) return <AuthScreen authConfig={authConfig} onLogin={submitLogin} onRegister={submitRegister} busy={loginBusy} error={loginError} message={loginMessage} />;

  return <div className="shell">
    <aside className="sidebar">
      <div className="brand"><div className="brand-mark">✚</div><div><strong>Shayam</strong><span>MEDICAL STORE</span></div></div>
      <div className="store-pill"><i className={connected ? 'online' : ''} />{connected ? 'Connected to inventory' : 'Backend disconnected'}</div>
      <nav>{MENU.map(([label, icon]) => <button key={label} className={page === label ? 'nav-item active' : 'nav-item'} onClick={() => setPage(label)}><b>{icon}</b>{label}</button>)}</nav>
      <div className="connection user-session"><span>Signed in as ({account.role === 'admin' ? 'Admin' : 'Staff'})</span><strong>{username}</strong><button className="button button-quiet" onClick={logout}>Log out</button></div>
      <div className="sidebar-foot">Inventory · Expiry · Reordering</div>
    </aside>

    <main className="main">
      <header className="topbar"><div><p className="eyebrow">{(storeSettings?.store_name || 'SHREE SHYAM MEDICAL STORE').toUpperCase()} <span>/</span> BIDHOLI, DEHRADUN</p><h1>{page}</h1></div><div className="top-actions"><span className="live-dot" />{connected ? 'Live data' : 'Waiting for connection'}<div className="notif-wrap"><button className="icon-button notif-button" type="button" aria-label="Notifications" title="Stock & expiry notifications" onClick={() => setNotifOpen((o) => !o)}>🔔{(notifSummary.unread_count + notifSummary.expired_batches) > 0 && <b className="notif-badge">{notifSummary.unread_count + notifSummary.expired_batches}</b>}</button>{notifOpen && <div className="notif-popover"><div className="notif-head"><strong>Notifications</strong><button type="button" onClick={() => setNotifOpen(false)}>×</button></div><div className="notif-stats"><span>Expired batches: <b>{notifSummary.expired_batches}</b></span><span>Expiring ≤ 30d: <b>{notifSummary.near_expiry_batches}</b></span></div>{notifSummary.alerts.length ? <ul className="notif-list">{notifSummary.alerts.map((a) => <li key={a.id}><span>{a.message}</span><button type="button" className="row-edit" onClick={() => dismissNotification(a.id)}>Dismiss</button></li>)}</ul> : <p className="muted">No unread low-stock alerts.</p>}</div>}</div><button className="profile-top-button" type="button" aria-label={`Open profile for ${username}`} title="Profile" onClick={() => setPage('Profile')}><span>{(username || '?').slice(0, 1).toUpperCase()}</span></button><button className="icon-button" type="button" aria-label="Refresh current view" aria-busy={busy} title={busy ? 'Refresh is running; click to refresh again' : 'Refresh current view'} onClick={refresh}>↻</button></div></header>
      {error && <div className="banner error-banner"><b>Could not complete request</b><span>{error}</span></div>}
      {notice && <div className="toast">✓ {notice}</div>}
      {busy && <div className="loading-line" />}
      {page === 'Overview' && <Overview summary={summary} stock={stock} attention={attention} topMedicines={topMedicines} />}
      {page === 'Inventory' && <Inventory stock={stock} medicines={medicines} categories={categories} account={account} onSave={saveMedicine} form={medicineForm} setForm={setMedicineForm} editingId={editingMedicineId} onEdit={editMedicine} onCancelEdit={() => { setEditingMedicineId(null); setMedicineForm(emptyMedicine); }} onDelete={(id) => deleteRecord(`/medicines/${id}`, 'medicine')} onThreshold={updateThreshold} />}
      {page === 'Receive stock' && <Receive medicines={medicines} suppliers={suppliers} batches={batches} movements={stockMovements} account={account} form={batchForm} setForm={setBatchForm} editingBatchId={editingBatchId} onEditBatch={editBatch} onCancelEditBatch={() => { setEditingBatchId(null); setBatchForm(emptyBatch); }} onDeleteBatch={(id) => deleteRecord(`/batches/${id}`, 'batch')} onSubmit={receiveBatch} onAddQuantity={addToExistingBatch} onAdjustStock={adjustBatch} />}
      {page === 'Billing' && <BillingInvoice canVoid={account?.role === 'admin'} />}
      {/* {page === 'Customers' && <CustomersPanel call={call} run={run} />} */}
      {page === 'Import data' && <ImportPanel file={importFile} setFile={(f) => { setImportFile(f); setImportPreview(null); setImportResult(null); }} preview={importPreview} autoResult={importResult} busy={importBusy} onAutoImport={autoImport} onPreview={previewImport} onCommit={commitImport} download={downloadTemplate} suppliers={suppliers} call={call} />}
      {/* {page === 'Suppliers' && <Suppliers suppliers={suppliers} medicines={medicines} batches={batches} call={call} run={run} onDelete={(id) => deleteRecord(`/suppliers/${id}`, 'supplier')} />} */}
      {page === 'Reports' && <ReportsPanel call={call} />}
      {/* {page === 'Calendar' && <Calendar month={calendarMonth} setMonth={setCalendarMonth} today={calendarToday} selected={calendarSelected} setSelected={setCalendarSelected} events={calendarEvents} call={call} run={run} onReload={loadCalendar} onAdjustBatch={adjustBatch} />} */}
      {/* {page === 'Forecast' && <Forecast medicines={medicines} id={forecastId} setId={(id) => { setForecastId(id); setForecastData(null); }} data={forecastData} onLoad={loadForecast} call={call} />} */}
      {page === 'Settings' && <StoreSettingsPanel settings={storeSettings} account={account} onSave={(values) => run(() => call('/settings', { method: 'PATCH', body: JSON.stringify(values) }), 'Store settings saved')} />}
      {page === 'Profile' && <Profile username={username} account={account} users={managedUsers} expiresAt={sessionExpiry} onLogout={logout} onUpdate={updateAdminCredentials} onUpdateOwnPassword={updateOwnPassword} onCreateUser={createStaffAccount} onUpdateUser={updateStaffAccount} />}
      <footer className="footer"><span>Medicine Inventory System</span><span>{new Date().toLocaleDateString('en-IN', { day: '2-digit', month: 'long', year: 'numeric' })}</span></footer>
    </main>
  </div>;
}

function AuthScreen({ authConfig, onLogin, onRegister, busy, error, message }) {
  const canRegister = Boolean(authConfig?.can_register);
  const isProd = authConfig?.app_env === 'production';
  const defaultMode = canRegister && !authConfig?.has_admin ? 'register' : 'login';
  const [mode, setMode] = useState(defaultMode);
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [regUsername, setRegUsername] = useState('');
  const [regPassword, setRegPassword] = useState('');
  const [regConfirm, setRegConfirm] = useState('');
  const [setupKey, setSetupKey] = useState('');
  const [localError, setLocalError] = useState('');
  const [rememberMe, setRememberMe] = useState(true);
  const [resetCode, setResetCode] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [confirmPassword, setConfirmPassword] = useState('');
  const [resetBusy, setResetBusy] = useState(false);
  const [resetEnabled, setResetEnabled] = useState(null);
  const [resetError, setResetError] = useState('');
  const [resetMessage, setResetMessage] = useState('');

  useEffect(() => {
    if (!canRegister && mode === 'register') setMode('login');
  }, [canRegister, mode]);

  useEffect(() => {
    request('/auth/password-reset/status').then((result) => setResetEnabled(result.enabled))
      .catch(() => setResetEnabled(false));
  }, []);

  async function requestResetCode(event) {
    event.preventDefault(); setResetBusy(true); setResetError(''); setResetMessage('');
    try {
      const result = await request('/auth/forgot-password', { method: 'POST', body: JSON.stringify({ username }) });
      setResetMessage(result.message);
      setMode('reset');
    } catch (e) { setResetError(e.message); }
    finally { setResetBusy(false); }
  }

  async function finishPasswordReset(event) {
    event.preventDefault(); setResetBusy(true); setResetError(''); setResetMessage('');
    if (newPassword !== confirmPassword) {
      setResetError('The new password and confirmation do not match.'); setResetBusy(false); return;
    }
    try {
      const result = await request('/auth/reset-password', { method: 'POST', body: JSON.stringify({ username, code: resetCode, new_password: newPassword }) });
      setPassword(''); setResetCode(''); setNewPassword(''); setConfirmPassword('');
      setResetMessage(result.message); setMode('login');
    } catch (e) { setResetError(e.message); }
    finally { setResetBusy(false); }
  }

  function submitCreateAccount(event) {
    event.preventDefault(); setLocalError('');
    if (regPassword !== regConfirm) {
      setLocalError('Password and confirmation do not match.'); return;
    }
    onRegister(event, regUsername.trim(), regPassword, setupKey);
  }

  const switchTab = (nextMode) => { setMode(nextMode); setLocalError(''); setResetError(''); setResetMessage(''); };
  const goToLogin = () => switchTab('login');
  const title = mode === 'register'
    ? 'Create account'
    : mode === 'forgot' ? 'Reset your password' : mode === 'reset' ? 'Enter reset code' : 'Welcome back';
  const subtitle = mode === 'register'
    ? (authConfig?.has_admin ? 'Register a new persistent store login.' : 'Create the first administrator account for your store.')
    : mode === 'forgot' ? 'We will email a one-time code to the owner’s recovery address.'
    : mode === 'reset' ? 'Enter the six-digit email code and choose a new password.'
    : 'Sign in with your saved store username and password.';

  return <main className="login-screen"><div className="login-art"><div className="login-brand"><div className="brand-mark">✚</div><div><strong>Shayam</strong><span>MEDICAL STORE</span></div></div><div className="login-message"><span>SMART INVENTORY</span><h1>Care starts with<br />being prepared.</h1><p>Keep stock visible, batches traceable and expiry dates in view.</p></div><div className="login-art-mark">✚</div><small>Bidholi · Dehradun</small></div><section className="login-card"><div className="login-mobile-brand"><div className="brand-mark">✚</div><strong>Shayam Medical Store</strong></div><span className="eyebrow">INVENTORY MANAGEMENT</span>
    {canRegister && (mode === 'login' || mode === 'register') && <div className="auth-tabs" role="tablist">
      <button type="button" role="tab" aria-selected={mode === 'login'} className={`auth-tab${mode === 'login' ? ' active' : ''}`} onClick={() => switchTab('login')}>Login</button>
      <button type="button" role="tab" aria-selected={mode === 'register'} className={`auth-tab${mode === 'register' ? ' active' : ''}`} onClick={() => switchTab('register')}>Register</button>
    </div>}
    <h2>{title}</h2><p className="login-subtitle">{subtitle}</p>{message && <div className="login-message-note" role="status">{message}</div>}{resetMessage && <div className="login-message-note" role="status">{resetMessage}</div>}
    {mode === 'login' && <form className="login-form" onSubmit={(e) => onLogin(e, username, password, rememberMe)}><label>Username<input required autoComplete="username" value={username} onChange={(e) => setUsername(e.target.value)} placeholder="Enter your username" /></label><label>Password<input required type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} placeholder="Enter your password" /></label><label className="remember-check"><input type="checkbox" checked={rememberMe} onChange={(e) => setRememberMe(e.target.checked)} />Keep me signed in on this computer (7 days)</label>{error && <div className="login-error" role="alert">{error}</div>}<button className="button button-primary full-width" disabled={busy}>{busy ? 'Signing in…' : 'Sign in'} <span>→</span></button><button type="button" className="login-link" onClick={() => switchTab('forgot')}>Forgot password?</button></form>}
    {mode === 'register' && <form className="login-form" onSubmit={submitCreateAccount}>
      <div className="login-message-note" role="status">{authConfig?.has_admin ? 'Creates a new store user account. Existing accounts remain saved in MySQL.' : 'You are creating the first administrator account for this store.'}</div>
      <label>Username<input required maxLength="100" autoComplete="username" value={regUsername} onChange={(e) => setRegUsername(e.target.value)} placeholder="Choose your username" /></label>
      <label>Password<input required type="password" minLength="12" maxLength="256" autoComplete="new-password" value={regPassword} onChange={(e) => setRegPassword(e.target.value)} placeholder="At least 12 characters" /></label>
      <label>Confirm password<input required type="password" minLength="12" maxLength="256" autoComplete="new-password" value={regConfirm} onChange={(e) => setRegConfirm(e.target.value)} placeholder="Re-enter password" /></label>
      {(authConfig?.requires_registration_key || authConfig?.requires_setup_key) && <label>{authConfig?.has_admin ? 'Registration key' : 'Setup key'}<input required type="password" value={setupKey} onChange={(e) => setSetupKey(e.target.value)} placeholder="Enter store registration key" /></label>}
      {(localError || error) && <div className="login-error" role="alert">{localError || error}</div>}
      <button className="button button-primary full-width" disabled={busy}>{busy ? 'Creating account…' : 'Create account & sign in'} <span>→</span></button>
    </form>}
    {mode === 'forgot' && <form className="login-form" onSubmit={requestResetCode}><label>Admin username<input required autoComplete="username" value={username} onChange={(e) => setUsername(e.target.value)} placeholder="Enter your admin username" /></label>{resetEnabled === false && <div className="login-recovery-note" role="status">Email recovery is not configured. Ask the system administrator to set the owner’s recovery email and SMTP mail settings.</div>}{resetError && <div className="login-error" role="alert">{resetError}</div>}<button className="button button-primary full-width" disabled={resetBusy || resetEnabled !== true}>{resetBusy ? 'Sending code…' : resetEnabled === null ? 'Checking email setup…' : 'Send reset code'} <span>→</span></button><button type="button" className="login-link" onClick={goToLogin}>Back to sign in</button></form>}
    {mode === 'reset' && <form className="login-form" onSubmit={finishPasswordReset}><label>Admin username<input required autoComplete="username" value={username} onChange={(e) => setUsername(e.target.value)} /></label><label>Six-digit email code<input required inputMode="numeric" autoComplete="one-time-code" pattern="[0-9]{6}" maxLength="6" value={resetCode} onChange={(e) => setResetCode(e.target.value.replace(/\D/g, '').slice(0, 6))} placeholder="000000" /></label><label>New password<input required type="password" minLength="12" maxLength="256" autoComplete="new-password" value={newPassword} onChange={(e) => setNewPassword(e.target.value)} placeholder="At least 12 characters" /></label><label>Confirm new password<input required type="password" minLength="12" maxLength="256" autoComplete="new-password" value={confirmPassword} onChange={(e) => setConfirmPassword(e.target.value)} placeholder="Re-enter the new password" /></label>{resetError && <div className="login-error" role="alert">{resetError}</div>}<button className="button button-primary full-width" disabled={resetBusy}>{resetBusy ? 'Resetting password…' : 'Reset password'} <span>→</span></button><button type="button" className="login-link" onClick={goToLogin}>Back to sign in</button></form>}
    <small className="login-foot">Authorized store staff only</small></section></main>;
}

function Overview({ summary, stock, attention, topMedicines }) {
  const methodLabel = summary?.sales_by_method
    ? `Cash ${money(summary.sales_by_method.cash)} · UPI ${money(summary.sales_by_method.upi)} · Card ${money(summary.sales_by_method.card)}`
    : 'Completed bills';
  const cards = [
    ['Low stock', summary?.low_stock_count ?? '—', 'Products to review'],
    ['Near expiry', attention.near_expiry.length, 'Batches · next 30 days'],
    ['Expired stock', attention.expired.length, 'Batches to remove or return'],
    ['Sales today', summary ? money(summary.sales_today) : '—', methodLabel],
  ];
  const low = stock.filter((row) => row.low_stock);
  return <>
    <section className="welcome"><div><span className="welcome-kicker">TODAY AT THE SHOP</span><h2>Stock and expiry check</h2><p>See what needs attention and record stock as it arrives.</p></div><div className="welcome-art">✚</div></section>
    <section className="metric-grid">{cards.map(([label, value, sub]) => <article className="metric-card" key={label}><span>{label}</span><strong>{value}</strong><small>{sub}</small></article>)}</section>
    <section className="content-grid">
      <article className="panel"><div className="panel-head"><div><p className="eyebrow">REORDER CHECK</p><h2>Low stock</h2></div><span className="count-badge">{low.length}</span></div>{low.length ? <div className="table-wrap"><table><thead><tr><th>Medicine</th><th>Available</th><th>Threshold</th></tr></thead><tbody>{low.slice(0, 10).map((item) => <tr key={item.id}><td><strong>{item.name}</strong></td><td><span className="status low">{item.quantity} units</span></td><td>{item.threshold_qty}</td></tr>)}</tbody></table></div> : <Empty>No medicines are below their reorder threshold.</Empty>}</article>
      <article className="panel"><div className="panel-head"><div><p className="eyebrow">EXPIRY CHECK</p><h2>Near expiry and expired</h2></div></div>
        {attention.expired.length > 0 && <><h3>Expired · do not sell</h3><div className="event-list">{attention.expired.slice(0, 8).map((item) => <div className="expiry-event" key={`expired-${item.batch_id}`}><span className="event-icon">!</span><div><b>{item.medicine}</b><small>Batch {item.batch_no} · expired {item.expiry_date}</small></div><strong>{item.quantity}<small> units</small></strong></div>)}</div></>}
        {attention.near_expiry.length > 0 && <><h3>Expires within 30 days</h3><div className="event-list">{attention.near_expiry.slice(0, 8).map((item) => <div className="expiry-event" key={`near-${item.batch_id}`}><span className="event-icon">⌛</span><div><b>{item.medicine}</b><small>Batch {item.batch_no} · expires {item.expiry_date}</small></div><strong>{item.quantity}<small> units</small></strong></div>)}</div></>}
        {!attention.expired.length && !attention.near_expiry.length && <Empty>No expired or near-expiry batches need review.</Empty>}
      </article>
    </section>
    {topMedicines && topMedicines.length > 0 && (
      <section className="panel stock-panel">
        <div className="panel-head"><div><p className="eyebrow">TOP MOVERS</p><h2>Top selling medicines (last 30 days)</h2></div></div>
        <div className="rank-list">{topMedicines.map((m, i) => <div className="rank-row" key={m.medicine_id}><span className="rank">#{i + 1}</span><span className="rank-name">{m.name}</span><b>{m.units} <small>units sold</small></b></div>)}</div>
      </section>
    )}
  </>;
}

function Inventory({ stock, medicines, categories, account, onSave, form, setForm, editingId, onEdit, onCancelEdit, onDelete, onThreshold }) {
  const isCashier = account?.role === 'cashier';
  const isAdmin = account?.role === 'admin';
  const change = (key, value) => setForm((old) => ({ ...old, [key]: value }));
  const [search, setSearch] = useState('');
  const [statusFilter, setStatusFilter] = useState('');
  const [categoryFilter, setCategoryFilter] = useState('');
  const [sortBy, setSortBy] = useState('name');
  const [sortDir, setSortDir] = useState('asc');
  const [pageIndex, setPageIndex] = useState(0);
  const [serverItems, setServerItems] = useState(null);
  const [totalItems, setTotalItems] = useState(0);
  const [barcodeInput, setBarcodeInput] = useState('');
  const [barcodeMatch, setBarcodeMatch] = useState(null);
  const [barcodeError, setBarcodeError] = useState('');
  const [showLabels, setShowLabels] = useState(false);
  const pageSize = 25;

  useEffect(() => {
    let active = true;
    const timer = setTimeout(async () => {
      try {
        const params = new URLSearchParams({
          offset: String(pageIndex * pageSize),
          limit: String(pageSize),
          sort_by: sortBy,
          sort_dir: sortDir,
        });
        if (search.trim()) params.set('search', search.trim());
        if (statusFilter) params.set('status', statusFilter);
        if (categoryFilter) params.set('category', categoryFilter);
        const { data, total } = await requestWithTotal(`/stock?${params}`);
        if (!active) return;
        setServerItems(data);
        setTotalItems(total);
      } catch {
        if (active) setServerItems(null);
      }
    }, 180);
    return () => { active = false; clearTimeout(timer); };
  }, [search, statusFilter, categoryFilter, sortBy, sortDir, pageIndex, stock]);

  const rowsToShow = serverItems ?? stock.slice(pageIndex * pageSize, (pageIndex + 1) * pageSize);
  const effectiveTotal = serverItems !== null ? totalItems : stock.length;
  const totalPages = Math.max(1, Math.ceil(effectiveTotal / pageSize));
  const safePage = Math.min(pageIndex, totalPages - 1);

  async function lookupBarcode(e) {
    e.preventDefault();
    setBarcodeError(''); setBarcodeMatch(null);
    const code = barcodeInput.trim();
    if (!code) return;
    try {
      const med = await request(`/medicines/barcode/${encodeURIComponent(code)}`);
      setBarcodeMatch(med);
      setSearch(med.name);
      setPageIndex(0);
    } catch (err) {
      setBarcodeError(err.message);
    }
  }

  return <div className="page-grid">
    <section className="panel form-panel"><div className="panel-head"><div><p className="eyebrow">CATALOG</p><h2>{editingId ? 'Edit medicine' : 'Add a medicine'}</h2></div></div><form className="form-grid" onSubmit={onSave}>
      <label className="wide">Medicine name<input required value={form.name} onChange={(e) => change('name', e.target.value)} placeholder="e.g. Paracetamol 500 mg" /></label>
      <label>Brand / marketed name<input value={form.brand_name} onChange={(e) => change('brand_name', e.target.value)} /></label>
      <label>Company<input value={form.company} onChange={(e) => change('company', e.target.value)} placeholder="Manufacturer" /></label>
      <label>Generic salt / ingredients<input value={form.generic_salt} onChange={(e) => change('generic_salt', e.target.value)} /></label>
      <label>Strength / volume<input value={form.power_or_volume} onChange={(e) => change('power_or_volume', e.target.value)} placeholder="e.g. 500 mg, 100 ml" /></label>
      <label>Category<input value={form.category} onChange={(e) => change('category', e.target.value)} placeholder="e.g. tablet, syrup" /></label>
      <label>Drug schedule<select value={form.schedule_type || 'OTC'} onChange={(e) => change('schedule_type', e.target.value)}><option value="OTC">OTC (General)</option><option value="H">Schedule H</option><option value="H1">Schedule H1</option><option value="X">Schedule X (Narcotic)</option></select></label>
      <label>Barcode<input value={form.barcode} onChange={(e) => change('barcode', e.target.value)} placeholder="Optional" /></label>
      <label>Unit price (₹)<input required type="number" min="0" step="0.01" value={form.price} onChange={(e) => change('price', e.target.value)} /></label>
      <label>Low-stock threshold<input required type="number" min="0" value={form.threshold_qty} onChange={(e) => change('threshold_qty', e.target.value)} /></label>
      <button className="button button-primary wide" type="submit" disabled={isCashier}>{editingId ? 'Save medicine changes' : 'Add to medicine list'} <span>→</span></button>
      {isCashier && <small className="field-note wide">Cashier role is view-only for medicine catalog edits.</small>}
      {editingId && <button className="button button-secondary wide" type="button" onClick={onCancelEdit}>Cancel editing</button>}
    </form>
    <form className="barcode-lookup-box" onSubmit={lookupBarcode}>
      <label>Quick barcode lookup<div className="barcode-row"><input value={barcodeInput} onChange={(e) => setBarcodeInput(e.target.value)} placeholder="Scan or enter barcode…" /><button className="button button-secondary" type="submit">Find</button></div></label>
      {barcodeError && <small className="login-error">{barcodeError}</small>}
      {barcodeMatch && <small className="preview-success">Found: {barcodeMatch.name} (₹{barcodeMatch.price})</small>}
    </form>
    </section>
    <section className="panel"><div className="panel-head"><div><p className="eyebrow">CURRENT CATALOG</p><h2>Stock by medicine</h2></div><div className="row-actions"><button type="button" className="button button-secondary compact-btn" onClick={() => setShowLabels((v) => !v)}>{showLabels ? 'Hide labels' : 'Print labels'}</button><span className="count-badge">{effectiveTotal}</span></div></div>
      <div className="filter-chips">{[['', 'All'], ['low_stock', 'Low stock'], ['out_of_stock', 'Out of stock'], ['near_expiry', 'Near expiry'], ['expired', 'Expired']].map(([val, label]) => <button key={val || 'all'} type="button" className={`chip${statusFilter === val ? ' active' : ''}`} onClick={() => { setStatusFilter(val); setPageIndex(0); }}>{label}</button>)}</div>
      <div className="table-filter filter-controls-row">
        <input type="search" aria-label="Filter medicines" placeholder="Search name, salt, company, barcode or rack…" value={search} onChange={(e) => { setSearch(e.target.value); setPageIndex(0); }} />
        <select aria-label="Filter by category" value={categoryFilter} onChange={(e) => { setCategoryFilter(e.target.value); setPageIndex(0); }}><option value="">All categories</option>{categories.map((c) => <option key={c} value={c}>{c}</option>)}</select>
        <select aria-label="Sort inventory" value={`${sortBy}:${sortDir}`} onChange={(e) => { const [sb, sd] = e.target.value.split(':'); setSortBy(sb); setSortDir(sd); setPageIndex(0); }}><option value="name:asc">Name (A–Z)</option><option value="quantity:asc">Units (Low–High)</option><option value="quantity:desc">Units (High–Low)</option><option value="price:desc">Price (High–Low)</option></select>
      </div>
      {showLabels && rowsToShow.length > 0 && (
        <div className="barcode-label-sheet">
          <div className="label-sheet-head"><strong>Printable Shelf / Barcode Stickers (Current Page)</strong><button type="button" className="button button-primary compact-btn" onClick={() => window.print()}>Print stickers</button></div>
          <div className="sticker-grid">{rowsToShow.map((row) => <div className="sticker-card" key={`lbl-${row.id}`}><b>{row.name}</b><small>{row.company || 'Generic'} · {money(row.price)}</small><code>{row.barcode || `MED-${String(row.id).padStart(5, '0')}`}</code>{row.shelves?.length > 0 && <small>Rack: {row.shelves.join(', ')}</small>}</div>)}</div>
        </div>
      )}
      <div className="table-wrap"><table><thead><tr><th>Medicine &amp; Salt</th><th>Category / Rack</th><th>Price</th><th>Units</th><th>Threshold</th><th>Manage</th></tr></thead><tbody>{rowsToShow.map((row) => <tr key={row.id}><td><strong>{row.name} {row.schedule_type && row.schedule_type !== 'OTC' && <span className="status low">Sch {row.schedule_type}</span>}</strong><small>{[row.company, row.generic_salt, row.power_or_volume].filter(Boolean).join(' · ') || 'Details not set'}</small>{row.barcode && <small>Barcode: {row.barcode}</small>}</td><td><span>{row.category || '—'}</span>{row.shelves?.length > 0 && <small>Rack: {row.shelves.join(', ')}</small>}</td><td>{money(row.price)}</td><td><span className={row.low_stock ? 'status low' : 'status good'}>{row.quantity}</span>{row.expired_quantity > 0 && <small className="muted">Exp: {row.expired_quantity}</small>}</td><td><input key={`${row.id}-${row.threshold_qty}`} className="small-input" aria-label={`Threshold for ${row.name}`} type="number" min="0" defaultValue={row.threshold_qty} onBlur={(e) => Number(e.target.value) !== row.threshold_qty && onThreshold(row.id, e.target.value)} /></td><td className="row-actions">{!isCashier && <button className="row-edit" onClick={() => onEdit(row)}>Edit</button>}{row.has_sales ? <small className="muted">Sales history</small> : isAdmin ? <button className="row-delete" onClick={() => onDelete(row.id)}>Delete</button> : <small className="muted">—</small>}</td></tr>)}</tbody></table>{!rowsToShow.length && <Empty>{medicines.length ? 'No matching medicines.' : 'Add your first medicine to start tracking stock.'}</Empty>}</div>
      {totalPages > 1 && <div className="pager-bar"><button type="button" className="button button-secondary" disabled={safePage === 0} onClick={() => setPageIndex(safePage - 1)}>← Previous</button><span>Page {safePage + 1} of {totalPages} ({effectiveTotal} items)</span><button type="button" className="button button-secondary" disabled={safePage + 1 >= totalPages} onClick={() => setPageIndex(safePage + 1)}>Next →</button></div>}
      <p className="field-note">Products with sales history stay in the catalog so past invoices remain traceable.</p></section>
  </div>;
}

function Receive({ medicines, suppliers, batches, movements, account, form, setForm, editingBatchId, onEditBatch, onCancelEditBatch, onDeleteBatch, onSubmit, onAddQuantity, onAdjustStock }) {
  const isCashier = account?.role === 'cashier';
  const isAdmin = account?.role === 'admin';
  const change = (key, value) => setForm((old) => ({ ...old, [key]: value }));
  const [batchSearch, setBatchSearch] = useState('');
  const [batchPage, setBatchPage] = useState(0);
  const pageSize = 25;
  const medNames = useMemo(() => Object.fromEntries(medicines.map((m) => [m.id, m.name])), [medicines]);
  const supNames = useMemo(() => Object.fromEntries(suppliers.map((s) => [s.id, s.name])), [suppliers]);
  const filteredBatches = useMemo(() => {
    const q = batchSearch.trim().toLocaleLowerCase();
    if (!q) return batches;
    return batches.filter((b) => `${medNames[b.medicine_id] || ''} ${b.batch_no} ${b.shelf_section || ''} ${b.hsn || ''}`.toLocaleLowerCase().includes(q));
  }, [batches, batchSearch, medNames]);
  const totalPages = Math.max(1, Math.ceil(filteredBatches.length / pageSize));
  const safePage = Math.min(batchPage, totalPages - 1);
  const pagedBatches = filteredBatches.slice(safePage * pageSize, (safePage + 1) * pageSize);

  return <>{!medicines.length && <div className="banner info-banner">Add a medicine in Inventory first, then record its received batch here.</div>}<section className="panel form-panel narrow-panel"><div className="panel-head"><div><p className="eyebrow">GOODS RECEIVED</p><h2>{editingBatchId ? 'Edit batch metadata' : 'Record a new batch'}</h2><p className="panel-copy">{editingBatchId ? 'Update batch dates, HSN, pricing, tax rates, supplier, or shelf location.' : 'Use this form for a new batch. To change unit count or edit metadata, use actions on the listed batches below.'}</p></div></div><form className="form-grid" onSubmit={onSubmit}>
      <label className="wide">Medicine<select required disabled={Boolean(editingBatchId)} value={form.medicine_id} onChange={(e) => change('medicine_id', e.target.value)}><option value="">Choose a medicine</option>{medicines.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}</select></label>
    <label>Batch number<input required value={form.batch_no} onChange={(e) => change('batch_no', e.target.value)} /></label>
    {!editingBatchId && <label>Quantity received<input required type="number" min="1" value={form.quantity} onChange={(e) => change('quantity', e.target.value)} /></label>}
    <label>Manufacturing date<input type="date" value={form.manufacturing_date} onChange={(e) => change('manufacturing_date', e.target.value)} /></label>
    <label>Expiry date<input required type="date" value={form.expiry_date} onChange={(e) => change('expiry_date', e.target.value)} /></label>
    <label>HSN<input maxLength="20" value={form.hsn} onChange={(e) => change('hsn', e.target.value)} /></label>
    <label>Original MRP<input type="number" min="0" step="0.01" value={form.o_mrp} onChange={(e) => change('o_mrp', e.target.value)} /></label>
    <label>Printed MRP<input type="number" min="0" step="0.01" value={form.mrp} onChange={(e) => change('mrp', e.target.value)} /></label>
    <label>Purchase rate (₹)<input type="number" min="0" step="0.01" value={form.purchase_rate} onChange={(e) => change('purchase_rate', e.target.value)} placeholder="Cost price" /></label>
    <label>Sale rate (₹)<input type="number" min="0" step="0.01" value={form.rate} onChange={(e) => change('rate', e.target.value)} /></label>
    <label>SGST %<input type="number" min="0" max="100" step="0.01" value={form.sgst_percent} onChange={(e) => change('sgst_percent', e.target.value)} /></label>
    <label>CGST %<input type="number" min="0" max="100" step="0.01" value={form.cgst_percent} onChange={(e) => change('cgst_percent', e.target.value)} /></label>
    <label className="wide">Shelf / rack section<input value={form.shelf_section} onChange={(e) => change('shelf_section', e.target.value)} placeholder="Optional" /></label>
    <label className="wide">Supplier (optional)<select value={form.supplier_id} onChange={(e) => change('supplier_id', e.target.value)}><option value="">No supplier selected</option>{suppliers.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select></label>
    <button className="button button-primary wide" type="submit" disabled={!medicines.length || isCashier}>{editingBatchId ? 'Save batch changes' : 'Save received stock'} <span>→</span></button>
    {editingBatchId && <button className="button button-secondary wide" type="button" onClick={onCancelEditBatch}>Cancel batch edit</button>}
  </form></section><section className="panel batch-list-panel"><div className="panel-head"><div><p className="eyebrow">SAVED STOCK</p><h2>Recorded batches</h2></div><span className="count-badge">{batches.length}</span></div>{batches.length ? <>
      <div className="table-filter"><input type="search" aria-label="Filter batches" placeholder="Search medicine, batch, HSN or rack…" value={batchSearch} onChange={(e) => { setBatchSearch(e.target.value); setBatchPage(0); }} /></div>
      <div className="table-wrap"><table><thead><tr><th>Medicine &amp; Rack</th><th>Batch / HSN</th><th>Expiry</th><th>Pricing / GST</th><th>Qty</th><th>Stock &amp; Batch actions</th></tr></thead><tbody>{pagedBatches.map((batch) => <tr key={batch.id}><td><strong>{medNames[batch.medicine_id] || 'Medicine'}</strong><small>{[batch.shelf_section ? `Rack ${batch.shelf_section}` : null, batch.supplier_id ? supNames[batch.supplier_id] : null].filter(Boolean).join(' · ') || 'No rack/supplier'}</small></td><td>{batch.batch_no}<small>HSN: {batch.hsn || '—'}</small></td><td>{batch.expiry_date}</td><td>MRP {batch.mrp ?? '—'} · Rate {batch.rate ?? '—'}<small>Cost {batch.purchase_rate ?? '—'} · GST {Number(batch.sgst_percent || 0) + Number(batch.cgst_percent || 0)}%</small></td><td>{batch.quantity}</td><td>{!isCashier ? <><div className="row-actions"><button type="button" className="row-edit" onClick={() => onEditBatch(batch)}>Edit</button>{isAdmin && <button type="button" className="row-delete" onClick={() => onDeleteBatch(batch.id)}>Delete</button>}</div><details className="stock-actions"><summary>Update units</summary><form onSubmit={(e) => { e.preventDefault(); const qty = Number(new FormData(e.currentTarget).get('quantity')); if (qty > 0) onAddQuantity(batch.id, qty); }}><label>Add received units<input name="quantity" type="number" min="1" required /></label><button className="row-edit">Receive more</button></form><form onSubmit={(e) => { e.preventDefault(); const data = new FormData(e.currentTarget); const delta = Number(data.get('quantity_delta')); const reason = String(data.get('reason') || ''); if (delta) onAdjustStock(batch.id, delta, reason); }}><label>Change units (+/-)<input name="quantity_delta" type="number" step="1" required /></label><label>Reason<select name="reason" required><option value="">Choose reason</option><option value="Damaged">Damaged</option><option value="Expired">Expired</option><option value="Count correction">Count correction</option><option value="Other">Other</option></select></label><button className="row-edit">Save adjustment</button></form></details></> : <small className="muted">View only</small>}</td></tr>)}</tbody></table></div>
      {totalPages > 1 && <div className="pager-bar"><button type="button" className="button button-secondary" disabled={safePage === 0} onClick={() => setBatchPage(safePage - 1)}>← Previous</button><span>Page {safePage + 1} of {totalPages}</span><button type="button" className="button button-secondary" disabled={safePage + 1 >= totalPages} onClick={() => setBatchPage(safePage + 1)}>Next →</button></div>}
    </> : <Empty>No batches have been recorded.</Empty>}</section><section className="panel"><div className="panel-head"><div><p className="eyebrow">AUDIT TRAIL</p><h2>Recent stock changes</h2></div></div>{movements.length ? <div className="table-wrap"><table><thead><tr><th>When</th><th>Medicine / batch</th><th>Change</th><th>Reason</th><th>Staff</th></tr></thead><tbody>{movements.slice(0, 20).map((movement) => <tr key={movement.id}><td>{parseUtcDate(movement.created_at).toLocaleString('en-IN')}</td><td>{movement.medicine_name}<small>{movement.batch_no}</small></td><td>{movement.quantity_delta > 0 ? '+' : ''}{movement.quantity_delta}</td><td>{movement.reason}</td><td>{movement.username || 'System/import'}</td></tr>)}</tbody></table></div> : <Empty>Stock changes will appear here as stock is received, sold, or adjusted.</Empty>}</section></>;
}

const blankPdfRow = () => ({ medicine_name: '', company: '', price: '', threshold_qty: 10, batch_no: '', manufacturing_date: '', expiry_date: '', quantity: 1, hsn: '', o_mrp: '', mrp: '', rate: '', sgst_percent: 0, cgst_percent: 0, shelf_section: '' });

function ImportPanel({ file, setFile, preview, autoResult, busy, onAutoImport, onPreview, onCommit, download, suppliers, call }) {
  const isVisual = preview?.format === 'pdf' || preview?.format === 'image';
  const [reviewRows, setReviewRows] = useState([]);
  const [supplierId, setSupplierId] = useState('');
  const [duplicateMode, setDuplicateMode] = useState('add_qty');
  const [forceReimport, setForceReimport] = useState(false);
  const [history, setHistory] = useState([]);

  useEffect(() => {
    if (isVisual) {
      setReviewRows(preview.rows?.length ? preview.rows.map((row) => ({ ...blankPdfRow(), ...row })) : [blankPdfRow()]);
    } else setReviewRows([]);
  }, [isVisual, preview]);

  useEffect(() => {
    call('/imports/history').then((rows) => { if (Array.isArray(rows)) setHistory(rows); }).catch(() => {});
  }, [call, autoResult]);

  const updateRow = (index, field, value) => setReviewRows((rows) => rows.map((row, i) => i === index ? { ...row, [field]: value } : row));
  const pdfRowsReady = reviewRows.length > 0 && reviewRows.every((row) =>
    row.medicine_name?.trim() && row.batch_no?.trim() && row.expiry_date && Number.isInteger(Number(row.quantity)) && Number(row.quantity) > 0 && row.price !== '' && Number.isFinite(Number(row.price)) && Number(row.price) >= 0 && Number.isInteger(Number(row.threshold_qty)) && Number(row.threshold_qty) >= 0
  );

  return <div className="content-grid import-grid">
    <section className="panel form-panel">
      <div className="panel-head"><div><p className="eyebrow">SUPPLIER STOCK</p><h2>Import Handwritten, Typed, or Sheet Data</h2><p className="panel-copy">Upload a PDF, photo/scan (.jpg, .png, .webp), Excel (.xlsx), or CSV. Auto-import matches existing stock, creates new items, and updates batches automatically.</p></div></div>
      <button className="text-button" onClick={download}>Download CSV template <span>↓</span></button>
      <label className="dropzone"><span className="upload-icon">↑</span><b>{file ? file.name : 'Choose PDF, Image, Excel (.xlsx) or CSV'}</b><small>{file ? `${(file.size / 1024).toFixed(1)} KB` : 'PDF, JPG, PNG, WEBP, XLSX or CSV · up to 10 MB'}</small><input type="file" accept=".csv,.xlsx,.pdf,.jpg,.jpeg,.png,.webp,text/csv,application/vnd.openxmlformats-officedocument.spreadsheetml.sheet,application/pdf,image/*" onChange={(e) => setFile(e.target.files?.[0] || null)} /></label>
      <div className="form-grid">
        <label>Supplier (optional)<select value={supplierId} onChange={(e) => setSupplierId(e.target.value)}><option value="">None</option>{suppliers.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select></label>
        <label>If batch exists<select value={duplicateMode} onChange={(e) => setDuplicateMode(e.target.value)}><option value="add_qty">Add quantity to existing</option><option value="fail">Cancel import (strict)</option><option value="skip">Skip duplicate row</option></select></label>
      </div>
      <label className="remember-check top-gap"><input type="checkbox" checked={forceReimport} onChange={(e) => setForceReimport(e.target.checked)} />Allow re-import if this exact file was imported before</label>
      <div className="import-action-row top-gap">
        <button className="button button-primary" disabled={!file || busy} onClick={() => onAutoImport({ supplierId, duplicateMode, forceReimport })}>{busy ? 'Extracting & updating stock…' : 'Auto-import & update stock'} <span>→</span></button>
        <button className="button button-secondary" disabled={!file || busy} onClick={onPreview}>{busy ? 'Reading…' : 'Preview & edit manually'}</button>
      </div>
      <p className="field-note top-gap">Handwritten or partial slips automatically match existing active batches or generate an <code>AUTO-*</code> batch flagged in notifications for verification.</p>
      {history.length > 0 && <details className="pdf-text-preview top-gap"><summary>Recent automatic &amp; folder imports ({history.length})</summary><ul className="import-history-list">{history.slice(0, 8).map((job) => <li key={job.id}><strong>{job.filename}</strong><small>{job.source_channel} · {job.extractor_used.replace('_', ' ')} · +{job.batches_created} new / +{job.batches_updated} updated</small></li>)}</ul></details>}
    </section>
    <section className="panel">
      <div className="panel-head"><div><p className="eyebrow">EXTRACTION &amp; STOCK STATUS</p><h2>{autoResult ? 'Auto-import complete' : 'Import preview'}</h2></div>{preview?.extractor_used && preview.extractor_used !== 'none' && <span className="extractor-pill">{preview.extractor_used.replace('_', ' ')}</span>}</div>
      {busy ? <Empty>Reading document and resolving medicine catalog… please wait.</Empty> : autoResult ? <>
        <div className="preview-success">✓ Imported via <b>{autoResult.extractor_used.replace('_', ' ')}</b> · {autoResult.medicines_created} new medicine(s), {autoResult.batches_created} batch(es) created, {autoResult.batches_updated} updated</div>
        {autoResult.warnings?.length > 0 && <div className="banner info-banner">{autoResult.warnings.join(' · ')}</div>}
        <div className="table-wrap"><table><thead><tr><th>Medicine</th><th>Match</th><th>Batch</th><th>Expiry</th><th>+Qty</th></tr></thead><tbody>{(autoResult.items || []).map((item, idx) => <tr key={`${item.medicine_id}-${item.batch_no}-${idx}`}><td><strong>{item.medicine_name}</strong></td><td>{item.match_type.replace('_', ' ')}</td><td>{item.batch_no}</td><td>{item.expiry_date}</td><td>+{item.quantity_added}</td></tr>)}</tbody></table></div>
      </> : preview ? isVisual ? <>
        <div className="preview-success">Document read · {preview.count} structured line{preview.count === 1 ? '' : 's'} found</div>
        <p className="field-note">{preview.message}</p>
        {Array.isArray(preview.page_images) && preview.page_images.length > 0 && (
          <details className="pdf-text-preview" open>
            <summary>Uploaded document preview ({preview.page_images.length} page{preview.page_images.length === 1 ? '' : 's'})</summary>
            <div className="pdf-page-previews">{preview.page_images.map((src, i) => <img key={i} src={src} alt={`Document page ${i + 1}`} />)}</div>
          </details>
        )}
        {preview.extracted_text && <details className="pdf-text-preview"><summary>View extracted invoice text</summary><pre>{preview.extracted_text}</pre></details>}
        <div className="pdf-row-editor">
          {reviewRows.map((row, index) => <fieldset className="pdf-import-row" key={index}>
            <legend>Invoice line {index + 1}</legend>
            <label>Medicine name *<input value={row.medicine_name} onChange={(e) => updateRow(index, 'medicine_name', e.target.value)} placeholder="Required" /></label>
            <label>Brand / Company<input value={row.company || row.brand_name || ''} onChange={(e) => updateRow(index, 'company', e.target.value)} /></label>
            <label>Batch number *<input value={row.batch_no} onChange={(e) => updateRow(index, 'batch_no', e.target.value)} placeholder="Required" /></label>
            <label>Manufacturing date<input type="date" value={row.manufacturing_date || ''} onChange={(e) => updateRow(index, 'manufacturing_date', e.target.value)} /></label>
            <label>Expiry date *<input type="date" value={row.expiry_date || ''} onChange={(e) => updateRow(index, 'expiry_date', e.target.value)} /></label>
            <label>Quantity *<input type="number" min="1" step="1" value={row.quantity} onChange={(e) => updateRow(index, 'quantity', e.target.value)} /></label>
            <label>Unit price (₹) *<input type="number" min="0" step="0.01" value={row.price} onChange={(e) => updateRow(index, 'price', e.target.value)} placeholder="0.00" /></label>
            <label>Reorder threshold<input type="number" min="0" step="1" value={row.threshold_qty} onChange={(e) => updateRow(index, 'threshold_qty', e.target.value)} /></label>
            <label>HSN<input value={row.hsn || ''} onChange={(e) => updateRow(index, 'hsn', e.target.value)} /></label>
            <label>MRP<input type="number" min="0" step="0.01" value={row.mrp ?? ''} onChange={(e) => updateRow(index, 'mrp', e.target.value)} /></label>
            <label>Sale rate<input type="number" min="0" step="0.01" value={row.rate ?? ''} onChange={(e) => updateRow(index, 'rate', e.target.value)} /></label>
            <label>Shelf / rack<input value={row.shelf_section || ''} onChange={(e) => updateRow(index, 'shelf_section', e.target.value)} /></label>
            <button type="button" className="remove-import-row" onClick={() => setReviewRows((rows) => rows.filter((_, i) => i !== index))} aria-label={`Remove invoice line ${index + 1}`}>Remove line</button>
          </fieldset>)}
          {!pdfRowsReady && <p className="field-note">Fill all required (*) fields — Medicine name, Batch number, Expiry date, Quantity, and Unit price — to save reviewed lines manually, or click <b>Auto-import &amp; update stock</b> to auto-assign missing batch/expiry.</p>}
          <div className="pdf-import-actions"><button type="button" className="button button-secondary" onClick={() => setReviewRows((rows) => [...rows, blankPdfRow()])}>+ Add medicine line</button><button className="button button-primary" disabled={!pdfRowsReady || busy} onClick={() => onCommit(reviewRows, { supplierId, duplicateMode })}>{busy ? 'Importing…' : 'Import reviewed rows'} <span>→</span></button></div>
        </div>
      </> : <>
        <div className="preview-success">✓ {preview.rows} {(preview.format || 'csv').toUpperCase()} rows passed validation</div>
        <div className="table-wrap"><table><thead><tr><th>Medicine</th><th>Batch</th><th>Expiry</th><th>Qty</th></tr></thead><tbody>{preview.sample.map((row) => <tr key={`${row.line}-${row.batch_no}`}><td>{row.medicine_name}</td><td>{row.batch_no}</td><td>{row.expiry_date}</td><td>{row.quantity}</td></tr>)}</tbody></table></div>
        {preview.rows > 10 && <small className="muted">Showing first 10 rows.</small>}
        <button className="button button-primary full-width top-gap" disabled={busy} onClick={() => onCommit(null, { supplierId, duplicateMode })}>{busy ? 'Importing…' : 'Import reviewed rows'} <span>→</span></button>
      </> : <Empty>Upload any handwritten note, typed invoice, photo, CSV, or Excel sheet and click Auto-import &amp; update stock.</Empty>}
    </section>
  </div>;
}

function Suppliers({ suppliers, medicines, batches, call, run, onDelete }) {
  const [supForm, setSupForm] = useState({ name: '', phone: '', email: '', gstin: '', dl_number: '', address: '', payment_terms_days: 0 });
  const [editingId, setEditingId] = useState(null);
  const [orders, setOrders] = useState([]);
  const [invoices, setInvoices] = useState([]);
  const [poSupplierId, setPoSupplierId] = useState('');
  const [poItems, setPoItems] = useState([{ medicine_id: '', ordered_qty: 10, expected_purchase_rate: '' }]);
  const [retBatchId, setRetBatchId] = useState('');
  const [retQty, setRetQty] = useState(1);
  const [retReason, setRetReason] = useState('Expired stock return');

  const loadProcurement = useCallback(async () => {
    const [poList, invList] = await Promise.all([call('/purchase-orders'), call('/purchase-invoices')]);
    setOrders(poList); setInvoices(invList);
  }, [call]);
  useEffect(() => { loadProcurement().catch(() => {}); }, [loadProcurement]);

  async function saveSupplier(e) {
    e.preventDefault();
    await run(async () => {
      await call(editingId ? `/suppliers/${editingId}` : '/suppliers', {
        method: editingId ? 'PATCH' : 'POST',
        body: JSON.stringify({ ...supForm, payment_terms_days: Number(supForm.payment_terms_days || 0) }),
      });
      setSupForm({ name: '', phone: '', email: '', gstin: '', dl_number: '', address: '', payment_terms_days: 0 });
      setEditingId(null);
    }, editingId ? 'Supplier updated' : 'Supplier saved');
  }

  async function fillLowStockPo() {
    const lows = await call('/purchase-orders/suggested-low-stock');
    if (!lows.length) return;
    setPoItems(lows.slice(0, 15).map((r) => ({ medicine_id: String(r.medicine_id), ordered_qty: r.suggested_qty, expected_purchase_rate: '' })));
  }

  async function createPo(e) {
    e.preventDefault();
    const valid = poItems.filter((i) => i.medicine_id && Number(i.ordered_qty) > 0);
    if (!valid.length) return;
    await run(async () => {
      await call('/purchase-orders', {
        method: 'POST',
        body: JSON.stringify({
          supplier_id: Number(poSupplierId),
          items: valid.map((i) => ({
            medicine_id: Number(i.medicine_id),
            ordered_qty: Number(i.ordered_qty),
            expected_purchase_rate: i.expected_purchase_rate === '' ? null : Number(i.expected_purchase_rate),
          })),
        }),
      });
      setPoItems([{ medicine_id: '', ordered_qty: 10, expected_purchase_rate: '' }]);
      await loadProcurement();
    }, 'Purchase order created');
  }

  async function receivePoQuick(po) {
    const invNo = window.prompt(`Supplier invoice number for ${po.po_number} (optional):`) || '';
    const defaultExp = new Date(Date.now() + 365 * 86400000).toISOString().slice(0, 10);
    await run(async () => {
      await call(`/purchase-orders/${po.id}/receive`, {
        method: 'POST',
        body: JSON.stringify({
          invoice_number: invNo || null,
          items: po.items.map((i, idx) => ({
            medicine_id: i.medicine_id,
            batch_no: `${po.po_number}-${idx + 1}`,
            expiry_date: defaultExp,
            quantity: i.ordered_qty,
            purchase_rate: i.expected_purchase_rate,
          })),
        }),
      });
      await loadProcurement();
    }, `PO ${po.po_number} received into stock`);
  }

  async function paySupplier(supplier) {
    const amt = window.prompt(`Enter payment amount for ${supplier.name} (Due: ₹${supplier.payable_due}):`, String(supplier.payable_due));
    if (!amt || Number(amt) <= 0) return;
    await run(async () => {
      await call(`/suppliers/${supplier.id}/payments`, { method: 'POST', body: JSON.stringify({ amount: Number(amt), payment_method: 'bank' }) });
      await loadProcurement();
    }, 'Supplier payment recorded');
  }

  async function submitPurchaseReturn(e) {
    e.preventDefault();
    await run(async () => {
      await call('/purchase-returns', { method: 'POST', body: JSON.stringify({ batch_id: Number(retBatchId), quantity: Number(retQty), reason: retReason }) });
      setRetBatchId(''); setRetQty(1);
    }, 'Stock returned to supplier');
  }

  const medNames = useMemo(() => Object.fromEntries(medicines.map((m) => [m.id, m.name])), [medicines]);

  return (
    <div className="content-grid">
      <section className="panel form-panel">
        <div className="panel-head"><div><p className="eyebrow">CONTACT DIRECTORY</p><h2>{editingId ? 'Edit supplier' : 'Add a supplier'}</h2></div></div>
        <form className="form-grid" onSubmit={saveSupplier}>
          <label className="wide">Supplier name<input required value={supForm.name} onChange={(e) => setSupForm((f) => ({ ...f, name: e.target.value }))} /></label>
          <label>Phone<input value={supForm.phone} onChange={(e) => setSupForm((f) => ({ ...f, phone: e.target.value }))} /></label>
          <label>Email<input type="email" value={supForm.email} onChange={(e) => setSupForm((f) => ({ ...f, email: e.target.value }))} /></label>
          <label>GSTIN<input value={supForm.gstin} onChange={(e) => setSupForm((f) => ({ ...f, gstin: e.target.value }))} /></label>
          <label>DL Number<input value={supForm.dl_number} onChange={(e) => setSupForm((f) => ({ ...f, dl_number: e.target.value }))} /></label>
          <label className="wide">Address<input value={supForm.address} onChange={(e) => setSupForm((f) => ({ ...f, address: e.target.value }))} /></label>
          <label>Credit days<input type="number" min="0" value={supForm.payment_terms_days} onChange={(e) => setSupForm((f) => ({ ...f, payment_terms_days: e.target.value }))} /></label>
          <button className="button button-primary wide" type="submit">{editingId ? 'Save supplier' : 'Add supplier'} <span>→</span></button>
          {editingId && <button className="button button-secondary wide" type="button" onClick={() => { setEditingId(null); setSupForm({ name: '', phone: '', email: '', gstin: '', dl_number: '', address: '', payment_terms_days: 0 }); }}>Cancel</button>}
        </form>
        <div className="barcode-lookup-box">
          <div className="panel-head"><div><p className="eyebrow">PURCHASE RETURN</p><h2>Return stock to supplier</h2></div></div>
          <form className="form-grid" onSubmit={submitPurchaseReturn}>
            <label className="wide">Batch<select required value={retBatchId} onChange={(e) => setRetBatchId(e.target.value)}><option value="">Select batch</option>{batches.filter((b) => b.quantity > 0).map((b) => <option key={b.id} value={b.id}>{medNames[b.medicine_id]} · {b.batch_no} (Qty {b.quantity}, Exp {b.expiry_date})</option>)}</select></label>
            <label>Quantity<input required type="number" min="1" value={retQty} onChange={(e) => setRetQty(e.target.value)} /></label>
            <label>Reason<input required minLength={3} value={retReason} onChange={(e) => setRetReason(e.target.value)} /></label>
            <button className="button button-secondary wide" type="submit">Deduct &amp; log return</button>
          </form>
        </div>
      </section>
      <section className="panel">
        <div className="panel-head"><div><p className="eyebrow">SUPPLIERS &amp; PAYABLES</p><h2>Saved distributors</h2></div><span className="count-badge">{suppliers.length}</span></div>
        {suppliers.length ? <div className="rank-list">{suppliers.map((s) => <div className="rank-row" key={s.id}><span className="avatar">{s.name.slice(0, 1).toUpperCase()}</span><div className="rank-name">{s.name}<small>{[s.phone, s.email, s.gstin ? `GST ${s.gstin}` : null].filter(Boolean).join(' · ') || 'No contact'}</small></div>{Number(s.payable_due) > 0 && <button type="button" className="row-edit" onClick={() => paySupplier(s)}>Pay ₹{s.payable_due}</button>}<button type="button" className="row-edit" onClick={() => { setEditingId(s.id); setSupForm({ name: s.name, phone: s.phone || '', email: s.email || '', gstin: s.gstin || '', dl_number: s.dl_number || '', address: s.address || '', payment_terms_days: s.payment_terms_days || 0 }); }}>Edit</button><button type="button" className="row-delete" onClick={() => onDelete(s.id)}>Delete</button></div>)}</div> : <Empty>No suppliers have been added.</Empty>}
        <div className="barcode-lookup-box">
          <div className="panel-head"><div><p className="eyebrow">PURCHASE ORDERS</p><h2>Create &amp; receive PO</h2></div><button type="button" className="button button-secondary compact-btn" onClick={fillLowStockPo}>Auto-fill low stock</button></div>
          <form className="form-grid" onSubmit={createPo}>
            <label className="wide">Supplier<select required value={poSupplierId} onChange={(e) => setPoSupplierId(e.target.value)}><option value="">Select supplier</option>{suppliers.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}</select></label>
            {poItems.map((it, idx) => <div key={idx} className="wide po-line-row"><select required value={it.medicine_id} onChange={(e) => setPoItems((p) => p.map((r, i) => i === idx ? { ...r, medicine_id: e.target.value } : r))}><option value="">Medicine</option>{medicines.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}</select><input required type="number" min="1" value={it.ordered_qty} onChange={(e) => setPoItems((p) => p.map((r, i) => i === idx ? { ...r, ordered_qty: e.target.value } : r))} placeholder="Qty" /><input type="number" step="0.01" min="0" value={it.expected_purchase_rate} onChange={(e) => setPoItems((p) => p.map((r, i) => i === idx ? { ...r, expected_purchase_rate: e.target.value } : r))} placeholder="Cost ₹" /></div>)}
            <button type="button" className="button button-secondary" onClick={() => setPoItems((p) => [...p, { medicine_id: '', ordered_qty: 10, expected_purchase_rate: '' }])}>+ Add item</button>
            <button type="submit" className="button button-primary">Create PO →</button>
          </form>
          {orders.length > 0 && <div className="table-wrap top-gap"><table><thead><tr><th>PO #</th><th>Supplier</th><th>Items</th><th>Status</th><th>Action</th></tr></thead><tbody>{orders.map((o) => <tr key={o.id}><td>{o.po_number}</td><td>{o.supplier_name}</td><td>{o.items.length} lines</td><td>{o.status}</td><td>{o.status === 'ordered' ? <button type="button" className="row-edit" onClick={() => receivePoQuick(o)}>Receive</button> : '—'}</td></tr>)}</tbody></table></div>}
          {invoices.length > 0 && <div className="table-wrap top-gap"><table><thead><tr><th>Supplier Bill</th><th>Date</th><th>Total</th><th>Due</th></tr></thead><tbody>{invoices.slice(0, 10).map((inv) => <tr key={inv.id}><td>{inv.invoice_number}<small>{inv.supplier_name}</small></td><td>{inv.invoice_date}</td><td>₹{inv.total_amount.toFixed(2)}</td><td>₹{inv.balance_due.toFixed(2)}</td></tr>)}</tbody></table></div>}
        </div>
      </section>
    </div>
  );
}

function ReportsPanel({ call }) {
  const todayStr = new Date().toISOString().slice(0, 10);
  const monthStartStr = `${todayStr.slice(0, 8)}01`;
  const [dateFrom, setDateFrom] = useState(monthStartStr);
  const [dateTo, setDateTo] = useState(todayStr);
  const [tab, setTab] = useState('sales');
  const [sales, setSales] = useState(null);
  const [profit, setProfit] = useState(null);
  const [valuation, setValuation] = useState(null);
  const [gst, setGst] = useState(null);
  const [scheduleRows, setScheduleRows] = useState([]);
  const [auditMovements, setAuditMovements] = useState([]);
  const [auditBills, setAuditBills] = useState([]);
  const [auditSearch, setAuditSearch] = useState('');

  const loadReports = useCallback(async () => {
    const q = `date_from=${dateFrom}&date_to=${dateTo}`;
    const [s, p, v, g, sch, am, ab] = await Promise.all([
      call(`/reports/sales-summary?${q}`),
      call(`/reports/profit-margin?${q}`).catch(() => null),
      call('/reports/valuation'),
      call(`/reports/gst?${q}`),
      call(`/reports/schedule-register?${q}`),
      call(`/audit/stock-movements?${q}&search=${encodeURIComponent(auditSearch.trim())}`).catch(() => []),
      call('/audit/bills').catch(() => []),
    ]);
    setSales(s); setProfit(p); setValuation(v); setGst(g); setScheduleRows(sch);
    setAuditMovements(am); setAuditBills(ab);
  }, [call, dateFrom, dateTo, auditSearch]);

  useEffect(() => { loadReports().catch(() => {}); }, [loadReports]);

  async function downloadCsv(path, filename) {
    const res = await fetch(`${API}${path}`, { credentials: 'include' });
    if (!res.ok) return;
    const url = URL.createObjectURL(await res.blob());
    const a = document.createElement('a'); a.href = url; a.download = filename; a.click();
    URL.revokeObjectURL(url);
  }

  return (
    <div className="stock-panel">
      <section className="panel stock-panel">
        <div className="panel-head"><div><p className="eyebrow">ANALYTICS &amp; COMPLIANCE</p><h2>Business &amp; GST reports</h2></div><div className="filter-controls-row"><input type="date" value={dateFrom} onChange={(e) => setDateFrom(e.target.value)} /><input type="date" value={dateTo} onChange={(e) => setDateTo(e.target.value)} /><button type="button" className="button button-secondary compact-btn" onClick={loadReports}>Refresh</button></div></div>
        <div className="filter-chips">
          {[['sales', 'Sales & Collection'], ['profit', 'Profit & Margin'], ['gst', 'GSTR-1 / HSN Summary'], ['valuation', 'Stock Valuation & Dead Stock'], ['schedule', 'Schedule H / H1 Register'], ['audit', 'Full Audit Log']].map(([k, lbl]) => (
            <button key={k} type="button" className={`chip${tab === k ? ' active' : ''}`} onClick={() => setTab(k)}>{lbl}</button>
          ))}
        </div>

        {tab === 'sales' && sales && <>
          <div className="metric-grid">
            <article className="metric-card"><span>Bills completed</span><strong>{sales.bill_count}</strong><small>{sales.date_from} to {sales.date_to}</small></article>
            <article className="metric-card"><span>Net sales</span><strong>₹{sales.net_sales.toFixed(2)}</strong><small>Refunds ₹{sales.total_refunds.toFixed(2)}</small></article>
            <article className="metric-card"><span>Cash + UPI</span><strong>₹{(sales.by_method.cash + sales.by_method.upi).toFixed(2)}</strong><small>Cash ₹{sales.by_method.cash} · UPI ₹{sales.by_method.upi}</small></article>
            <article className="metric-card"><span>Card + Credit</span><strong>₹{(sales.by_method.card + sales.by_method.credit).toFixed(2)}</strong><small>Card ₹{sales.by_method.card} · Credit ₹{sales.by_method.credit}</small></article>
          </div>
          <div className="pager-bar"><span className="muted">Completed invoices in period</span><button type="button" className="button button-secondary compact-btn" onClick={() => downloadCsv(`/reports/sales-summary?date_from=${dateFrom}&date_to=${dateTo}&format=csv`, `sales_${dateFrom}_${dateTo}.csv`)}>Export Sales CSV ↓</button></div>
          <div className="table-wrap"><table><thead><tr><th>Invoice</th><th>Date</th><th>Customer</th><th>Method</th><th>Net Total</th></tr></thead><tbody>{sales.bills.map((b) => <tr key={b.id}><td>{b.invoice_no}</td><td>{b.bill_date}</td><td>{b.customer_name}</td><td>{b.payment_method.toUpperCase()}</td><td>₹{b.net_total.toFixed(2)}</td></tr>)}</tbody></table></div>
        </>}

        {tab === 'profit' && (profit ? <>
          <div className="metric-grid">
            <article className="metric-card"><span>Net taxable revenue</span><strong>₹{profit.net_taxable_revenue.toFixed(2)}</strong><small>Excl. GST</small></article>
            <article className="metric-card"><span>Known purchase cost</span><strong>₹{profit.known_cogs.toFixed(2)}</strong><small>{profit.missing_cost_lines} lines missing purchase rate</small></article>
            <article className="metric-card"><span>Estimated profit</span><strong>₹{profit.gross_profit.toFixed(2)}</strong><small>Margin {profit.margin_percent}%</small></article>
          </div>
          <div className="table-wrap"><table><thead><tr><th>Medicine</th><th>Qty sold</th><th>Revenue</th><th>Known cost</th><th>Profit</th></tr></thead><tbody>{profit.items.map((it) => <tr key={it.name}><td>{it.name}{!it.has_cost && <small>Missing cost on some batches</small>}</td><td>{it.qty}</td><td>₹{it.revenue.toFixed(2)}</td><td>₹{it.cost.toFixed(2)}</td><td>₹{it.profit.toFixed(2)}</td></tr>)}</tbody></table></div>
        </> : <p className="muted">Profit reports require manager/admin access.</p>)}

        {tab === 'gst' && gst && <>
          <div className="pager-bar"><span>B2B Total: <b>₹{gst.b2b_total.toFixed(2)}</b> · B2C Total: <b>₹{gst.b2c_total.toFixed(2)}</b></span><button type="button" className="button button-secondary compact-btn" onClick={() => downloadCsv(`/reports/gst?date_from=${dateFrom}&date_to=${dateTo}&format=csv`, `gstr1_hsn_${dateFrom}_${dateTo}.csv`)}>Export GSTR-1 HSN CSV ↓</button></div>
          <div className="table-wrap"><table><thead><tr><th>HSN</th><th>Rate %</th><th>Qty</th><th>Taxable</th><th>SGST</th><th>CGST</th><th>IGST</th><th>Total GST</th></tr></thead><tbody>{gst.hsn_summary.map((h, i) => <tr key={i}><td>{h.hsn}</td><td>{h.gst_rate}%</td><td>{h.qty}</td><td>₹{h.taxable_value.toFixed(2)}</td><td>₹{h.sgst.toFixed(2)}</td><td>₹{h.cgst.toFixed(2)}</td><td>₹{h.igst.toFixed(2)}</td><td>₹{h.total_tax.toFixed(2)}</td></tr>)}</tbody></table></div>
        </>}

        {tab === 'valuation' && valuation && <>
          <div className="metric-grid">
            <article className="metric-card"><span>Stock cost value</span><strong>₹{valuation.active_cost_value.toFixed(2)}</strong><small>Active unexpired batches</small></article>
            <article className="metric-card"><span>Stock sale value</span><strong>₹{valuation.active_sale_value.toFixed(2)}</strong><small>MRP ₹{valuation.active_mrp_value.toFixed(2)}</small></article>
            <article className="metric-card"><span>Expired loss</span><strong>₹{valuation.expired_loss_value.toFixed(2)}</strong><small>{valuation.expired_units} expired units</small></article>
            <article className="metric-card"><span>Slow/dead batches</span><strong>{valuation.dead_stock.length}</strong><small>0 sales in {valuation.dead_stock_days}d</small></article>
          </div>
          <div className="table-wrap"><table><thead><tr><th>Medicine</th><th>Batch</th><th>Expiry</th><th>Qty</th><th>Est. Cost</th></tr></thead><tbody>{valuation.dead_stock.map((d, i) => <tr key={i}><td>{d.medicine}</td><td>{d.batch_no}</td><td>{d.expiry_date}</td><td>{d.quantity}</td><td>₹{d.cost_value.toFixed(2)}</td></tr>)}</tbody></table></div>
        </>}

        {tab === 'schedule' && (
          <div className="table-wrap"><table><thead><tr><th>Date</th><th>Invoice</th><th>Patient</th><th>Prescribed By</th><th>Medicine</th><th>Schedule</th><th>Batch</th><th>Qty</th></tr></thead><tbody>{scheduleRows.map((r, i) => <tr key={i}><td>{r.bill_date}</td><td>{r.invoice_no}</td><td>{r.patient_name}<small>{r.patient_phone}</small></td><td>{r.doctor_name}</td><td>{r.medicine_name}</td><td><span className="status low">Sch {r.schedule_type}</span></td><td>{r.batch_no}</td><td>{r.qty}</td></tr>)}</tbody></table>{!scheduleRows.length && <Empty>No Schedule H / H1 / X sales in this date range.</Empty>}</div>
        )}

        {tab === 'audit' && <>
          <div className="table-filter filter-controls-row"><input type="search" placeholder="Filter stock audit by medicine, batch or reason…" value={auditSearch} onChange={(e) => setAuditSearch(e.target.value)} /><button type="button" className="button button-secondary compact-btn" onClick={loadReports}>Filter</button></div>
          <div className="table-wrap"><table><thead><tr><th>When</th><th>Medicine / Batch</th><th>Type</th><th>Delta</th><th>Reason</th><th>Staff</th></tr></thead><tbody>{auditMovements.map((m) => <tr key={m.id}><td>{parseUtcDate(m.created_at).toLocaleString('en-IN')}</td><td>{m.medicine_name}<small>{m.batch_no}</small></td><td>{m.movement_type}</td><td>{m.quantity_delta > 0 ? `+${m.quantity_delta}` : m.quantity_delta}</td><td>{m.reason}</td><td>{m.username}</td></tr>)}</tbody></table></div>
          <h3 className="top-gap">Invoice Audit (Created / Voided By)</h3>
          <div className="table-wrap"><table><thead><tr><th>Invoice</th><th>Date</th><th>Status</th><th>Total</th><th>Created by</th><th>Voided by</th></tr></thead><tbody>{auditBills.map((b) => <tr key={b.id}><td>{b.invoice_no}</td><td>{b.bill_date}</td><td>{b.status}</td><td>₹{b.grand_total}</td><td>{b.created_by}</td><td>{b.voided_by}{b.void_reason ? ` (${b.void_reason})` : ''}</td></tr>)}</tbody></table></div>
        </>}
      </section>
    </div>
  );
}

function Forecast({ medicines, id, setId, data, onLoad, call }) {
  const [bulkPlan, setBulkPlan] = useState([]);
  useEffect(() => { call('/reports/reorder-plan').then(setBulkPlan).catch(() => {}); }, [call]);
  return <>
    <div className="content-grid forecast-grid"><section className="panel form-panel"><div className="panel-head"><div><p className="eyebrow">REORDER PLANNING</p><h2>Single-item forecast</h2><p className="panel-copy">Estimate 30-day demand based on recorded sales during the last 14 days.</p></div></div><label>Medicine<select value={id} onChange={(e) => setId(e.target.value)}><option value="">Choose a medicine</option>{medicines.map((m) => <option key={m.id} value={m.id}>{m.name}</option>)}</select></label><button className="button button-primary full-width top-gap" disabled={!id} onClick={onLoad}>Generate estimate <span>→</span></button></section>{data ? <section className="panel forecast-result"><p className="eyebrow">30-DAY ESTIMATE</p><h2>{medicines.find((m) => m.id === data.medicine_id)?.name}</h2><div className="forecast-number">{data.forecast_30_day_units}<small> units</small></div><p className="muted">Based on {data.avg_daily_units} average units sold per day across 14 days.</p><div className="reorder-box"><span>Suggested reorder</span><b>{data.suggested_reorder_units} units</b></div><small className="muted">Current unexpired stock: {data.current_stock} units · Includes the medicine's low-stock threshold as a buffer.</small></section> : <section className="panel forecast-empty"><span className="forecast-mark">↗</span><h2>Plan the next order</h2><p className="muted">Choose a medicine to inspect its 30-day velocity, or review the store-wide reorder plan below.</p></section>}</div>
    <section className="panel stock-panel">
      <div className="panel-head"><div><p className="eyebrow">BULK REORDER PLANNER</p><h2>All medicines needing reorder</h2></div><span className="count-badge">{bulkPlan.length}</span></div>
      {bulkPlan.length ? <div className="table-wrap"><table><thead><tr><th>Medicine</th><th>Stock</th><th>Threshold</th><th>14d Sold</th><th>Days cover</th><th>Suggested order</th></tr></thead><tbody>{bulkPlan.slice(0, 50).map((r) => <tr key={r.medicine_id}><td><strong>{r.name}</strong></td><td>{r.current_stock}</td><td>{r.threshold_qty}</td><td>{r.sold_window} ({r.avg_daily}/day)</td><td>{r.days_of_cover >= 999 ? '∞' : `${r.days_of_cover}d`}</td><td><span className="status low">{r.suggested_reorder_units} units</span></td></tr>)}</tbody></table></div> : <Empty>All stocked medicines currently meet reorder thresholds.</Empty>}
    </section>
  </>;
}

function Calendar({ month, setMonth, today, selected, setSelected, events, call, run, onReload, onAdjustBatch }) {
  const year = month.getFullYear();
  const monthIndex = month.getMonth();
  const todayKey = localDateKey(today);
  const selectedKey = localDateKey(selected);
  const [remTitle, setRemTitle] = useState('');
  const [remCategory, setRemCategory] = useState('other');
  const firstWeekday = new Date(year, monthIndex, 1).getDay();
  const dayCount = new Date(year, monthIndex + 1, 0).getDate();
  const cells = [...Array(firstWeekday).fill(null), ...Array.from({ length: dayCount }, (_, i) => i + 1)];
  while (cells.length % 7) cells.push(null);
  const byDate = events.reduce((map, event) => ({ ...map, [event.date]: [...(map[event.date] || []), event] }), {});
  const selectedEvents = byDate[selectedKey] || [];
  const upcomingEvents = events.filter((event) => event.date >= todayKey).slice(0, 6);
  const monthLabel = month.toLocaleDateString('en-IN', { month: 'long', year: 'numeric' });

  function changeMonth(amount) {
    const next = new Date(year, monthIndex + amount, 1);
    setMonth(next); setSelected(next);
  }
  function jumpToday() {
    setMonth(new Date(today.getFullYear(), today.getMonth(), 1)); setSelected(today);
  }
  async function addReminder(e) {
    e.preventDefault();
    await run(async () => {
      await call('/calendar/reminders', { method: 'POST', body: JSON.stringify({ reminder_date: selectedKey, title: remTitle, category: remCategory }) });
      setRemTitle('');
      await onReload();
    }, 'Reminder added');
  }
  async function toggleReminder(event) {
    await run(async () => {
      await call(`/calendar/reminders/${event.reminder_id}`, { method: 'PATCH', body: JSON.stringify({ is_completed: !event.is_completed }) });
      await onReload();
    });
  }
  async function removeReminder(event) {
    await run(async () => {
      await call(`/calendar/reminders/${event.reminder_id}`, { method: 'DELETE' });
      await onReload();
    }, 'Reminder removed');
  }

  return <div className="calendar-layout reminders-layout"><section className="panel calendar-panel"><div className="calendar-heading"><div><p className="eyebrow">REMINDERS &amp; DATES</p><h2>{monthLabel}</h2></div><div className="calendar-controls"><button className="calendar-today" onClick={jumpToday}>Today</button><button aria-label="Previous month" onClick={() => changeMonth(-1)}>‹</button><button aria-label="Next month" onClick={() => changeMonth(1)}>›</button></div></div><div className="calendar-grid weekday-row">{['Sun','Mon','Tue','Wed','Thu','Fri','Sat'].map((day) => <span key={day}>{day}</span>)}</div><div className="calendar-grid day-grid">{cells.map((day, index) => {
    if (!day) return <span className="calendar-day blank" key={`blank-${index}`} />;
    const date = new Date(year, monthIndex, day);
    const key = localDateKey(date);
    const classes = ['calendar-day', key === todayKey ? 'is-today' : '', key === selectedKey ? 'is-selected' : '', byDate[key] ? 'has-events' : ''].filter(Boolean).join(' ');
    return <button className={classes} key={key} onClick={() => setSelected(date)} aria-label={`${date.toLocaleDateString('en-IN', { dateStyle: 'full' })}${byDate[key] ? `, ${byDate[key].length} events` : ''}`}><span>{day}</span>{byDate[key] && <i />}</button>;
  })}</div><div className="calendar-legend"><span><i className="today-dot" />Today</span><span><i className="expiry-dot" />Expiry / Reminder</span><small>Select any date to add a store reminder.</small></div></section><section className="panel calendar-events"><p className="eyebrow">{selectedEvents.length ? 'SELECTED DATE' : 'UPCOMING REMINDERS'}</p><h2>{selected.toLocaleDateString('en-IN', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' })}</h2>
    <form className="form-grid top-gap" onSubmit={addReminder}>
      <label className="wide">Add reminder for {selectedKey}<input required value={remTitle} onChange={(e) => setRemTitle(e.target.value)} placeholder="e.g. DL renewal or supplier payment" /></label>
      <label>Category<select value={remCategory} onChange={(e) => setRemCategory(e.target.value)}><option value="other">General</option><option value="license">License</option><option value="payment">Payment</option><option value="reorder">Reorder</option></select></label>
      <button type="submit" className="button button-primary">Save reminder</button>
    </form>
    {selectedEvents.length ? <div className="event-list top-gap">{selectedEvents.map((event) => event.type === 'reminder' ? (
      <article className="expiry-event" key={event.id}><span className="event-icon">★</span><div><b style={{ textDecoration: event.is_completed ? 'line-through' : 'none' }}>{event.title}</b><small>{event.category}</small></div><div className="row-actions"><button type="button" className="row-edit" onClick={() => toggleReminder(event)}>{event.is_completed ? 'Undo' : 'Done'}</button><button type="button" className="row-delete" onClick={() => removeReminder(event)}>Delete</button></div></article>
    ) : (
      <article className="expiry-event" key={event.id}><span className="event-icon">⌛</span><div><b>{event.medicine}</b><small>Batch {event.batch_no} · {event.quantity} units</small></div><button type="button" className="row-delete" onClick={() => { if (window.confirm(`Write off all ${event.quantity} units of ${event.medicine} (${event.batch_no}) as Expired?`)) onAdjustBatch(event.batch_id, -event.quantity, 'Expired').then(onReload); }}>Write off</button></article>
    ))}</div> : upcomingEvents.length ? <><p className="event-count">Upcoming dates this month</p><div className="event-list">{upcomingEvents.map((event) => <button className="expiry-event reminder-button" key={event.id} onClick={() => { const [y, m, d] = event.date.split('-').map(Number); setSelected(new Date(y, m - 1, d)); }}><span className="event-icon">{event.type === 'reminder' ? '★' : '⌛'}</span><div><b>{event.type === 'reminder' ? event.title : event.medicine}</b><small>{event.date} · {event.type === 'reminder' ? event.category : `Batch ${event.batch_no}`}</small></div><strong>{event.type === 'reminder' ? '' : `${event.quantity} units`}</strong></button>)}</div></> : <div className="no-events"><span>✓</span><p>No batch expiries or reminders on this date.</p></div>}
  </section></div>;
}

function Profile({ username, account, users, expiresAt, onLogout, onUpdate, onUpdateOwnPassword, onCreateUser, onUpdateUser }) {
  const [currentPassword, setCurrentPassword] = useState('');
  const [newUsername, setNewUsername] = useState('');
  const [newPassword, setNewPassword] = useState('');
  const [staffUsername, setStaffUsername] = useState('');
  const [staffPassword, setStaffPassword] = useState('');
  const [staffRole, setStaffRole] = useState('pharmacist');
  const [staffEmail, setStaffEmail] = useState('');
  const [selfCurrent, setSelfCurrent] = useState('');
  const [selfNew, setSelfNew] = useState('');
  const [actionError, setActionError] = useState('');
  const expiryLabel = expiresAt && !Number.isNaN(expiresAt.getTime())
    ? expiresAt.toLocaleString('en-IN', { dateStyle: 'medium', timeStyle: 'short' }) : 'Unavailable';
  const isAdmin = account?.role === 'admin';

  async function changeCredentials(event) {
    event.preventDefault(); setActionError('');
    if (!newUsername.trim() && !newPassword) { setActionError('Enter a new username or password.'); return; }
    try {
      await onUpdate({ current_password: currentPassword, username: newUsername.trim() || null, new_password: newPassword || null });
    } catch (e) { setActionError(e.message); }
  }

  async function changeOwnPassword(event) {
    event.preventDefault(); setActionError('');
    try {
      await onUpdateOwnPassword({ current_password: selfCurrent, new_password: selfNew });
    } catch (e) { setActionError(e.message); }
  }

  async function createAccount(event) {
    event.preventDefault(); setActionError('');
    try {
      await onCreateUser({ username: staffUsername.trim(), password: staffPassword, role: staffRole, email: staffEmail.trim() || null });
      setStaffUsername(''); setStaffPassword(''); setStaffEmail('');
    } catch (e) { setActionError(e.message); }
  }

  async function downloadBackup() {
    const res = await fetch(`${API}/admin/backup/download`, { credentials: 'include' });
    if (!res.ok) { setActionError('Could not download backup.'); return; }
    const url = URL.createObjectURL(await res.blob());
    const a = document.createElement('a'); a.href = url; a.download = `shree_shyam_backup_${new Date().toISOString().slice(0, 10)}.json`; a.click();
    URL.revokeObjectURL(url);
  }

  async function resetStaffPassword(user) {
    const next = window.prompt(`Enter a new password (12+ characters) for ${user.username}:`);
    if (!next) return;
    setActionError('');
    try {
      await onUpdateUser(user.id, { new_password: next }, `Password reset for ${user.username}`);
    } catch (e) { setActionError(e.message); }
  }

  async function toggleUserActive(user) {
    setActionError('');
    try {
      await onUpdateUser(user.id, { is_active: !user.is_active }, `${user.username} ${user.is_active ? 'deactivated' : 'activated'}`);
    } catch (e) { setActionError(e.message); }
  }

  return <div className="profile-layout"><section className="panel profile-card"><div className="profile-hero"><div className="profile-avatar">{(username || '?').slice(0, 1).toUpperCase()}</div><div><p className="eyebrow">STORE ACCOUNT</p><h2>{username || 'Signed-in user'}</h2><span className="profile-status"><i /> Active session · {isAdmin ? 'Admin' : 'Staff'}</span></div></div><div className="profile-details"><div><span>Username</span><strong>{username || '—'}</strong></div><div><span>Account</span><strong>Shayam Medical Store</strong></div><div><span>Access level</span><strong>{isAdmin ? 'Administrator' : 'Store staff'}</strong></div><div><span>Session expires</span><strong>{expiryLabel}</strong></div></div><button className="button button-secondary signout-button" onClick={onLogout}>Sign out <span>→</span></button></section>
    <section className="panel profile-note"><span className="profile-note-icon">✓</span><p className="eyebrow">ACCOUNT ACCESS</p><h2>{isAdmin ? 'Administrator account' : `Store staff (${account?.role || 'user'})`}</h2><p>{isAdmin ? 'You share the same store dashboard and can manage accounts, roles, and database backups below.' : 'Permissions depend on your assigned role (Pharmacist or Cashier).'}</p>{isAdmin && <button type="button" className="button button-secondary top-gap" onClick={downloadBackup}>Download database backup (JSON) ↓</button>}<button className="text-button top-gap" onClick={onLogout}>Sign out of this session <span>→</span></button></section>
    {!account ? <section className="panel profile-admin-panel"><p className="muted">Loading account permissions…</p></section> : isAdmin ? <><section className="panel profile-admin-panel"><div className="panel-head"><div><p className="eyebrow">ADMIN ONLY</p><h2>Change admin login</h2></div></div><form className="form-grid" onSubmit={changeCredentials}><label>Current password<input required type="password" autoComplete="current-password" value={currentPassword} onChange={(e) => setCurrentPassword(e.target.value)} /></label><label>New username<input value={newUsername} onChange={(e) => setNewUsername(e.target.value)} placeholder={username} autoComplete="off" /></label><label className="wide">New password<input type="password" minLength="12" autoComplete="new-password" value={newPassword} onChange={(e) => setNewPassword(e.target.value)} placeholder="Leave blank to keep current password" /></label><p className="field-note wide">Use at least 12 characters. Changing credentials signs you out so you can sign in again.</p>{actionError && <p className="login-error wide" role="alert">{actionError}</p>}<button className="button button-primary wide">Update admin credentials <span>→</span></button></form></section><section className="panel profile-admin-panel"><div className="panel-head"><div><p className="eyebrow">STAFF ACCESS</p><h2>Manage store accounts</h2></div></div><form className="form-grid" onSubmit={createAccount}><label>Username<input required maxLength="100" value={staffUsername} onChange={(e) => setStaffUsername(e.target.value)} autoComplete="off" /></label><label>Password<input required type="password" minLength="12" value={staffPassword} onChange={(e) => setStaffPassword(e.target.value)} autoComplete="new-password" /></label><label>Role<select value={staffRole} onChange={(e) => setStaffRole(e.target.value)}><option value="pharmacist">Pharmacist (Inventory + Billing)</option><option value="cashier">Cashier (Billing + Customers only)</option><option value="admin">Administrator</option></select></label><label>Recovery email (optional)<input type="email" value={staffEmail} onChange={(e) => setStaffEmail(e.target.value)} placeholder="For Forgot Password" /></label><p className="field-note wide">Cashiers can create bills and collect customer payments, while Pharmacists also receive and adjust stock.</p><button className="button button-secondary wide">Create user account <span>＋</span></button></form>{users.length > 0 && <div className="managed-users"><h3>Accounts</h3>{users.map((user) => <div className="managed-user" key={user.id}><span>{user.username} {!user.is_active && <small className="muted">(Disabled)</small>}{user.email && <small className="muted"> · {user.email}</small>}</span><div className="row-actions"><select aria-label={`Role for ${user.username}`} disabled={user.id === account.id} value={user.role} onChange={(e) => onUpdateUser(user.id, { role: e.target.value }, `${user.username} role updated`)}><option value="admin">admin</option><option value="pharmacist">pharmacist</option><option value="cashier">cashier</option><option value="user">user</option></select>{user.id !== account.id && <><button type="button" className="row-edit" onClick={() => resetStaffPassword(user)}>Reset password</button><button type="button" className={user.is_active ? 'row-delete' : 'row-edit'} onClick={() => toggleUserActive(user)}>{user.is_active ? 'Disable' : 'Enable'}</button></>}</div></div>)}</div>}</section></> : <section className="panel profile-admin-panel"><div className="panel-head"><div><p className="eyebrow">ACCOUNT SECURITY</p><h2>Change my password</h2></div></div><form className="form-grid" onSubmit={changeOwnPassword}><label>Current password<input required type="password" autoComplete="current-password" value={selfCurrent} onChange={(e) => setSelfCurrent(e.target.value)} /></label><label>New password<input required type="password" minLength="12" autoComplete="new-password" value={selfNew} onChange={(e) => setSelfNew(e.target.value)} placeholder="At least 12 characters" /></label>{actionError && <p className="login-error wide" role="alert">{actionError}</p>}<button className="button button-primary wide">Update my password <span>→</span></button></form></section>}
  </div>;
}

function CustomersPanel({ call, run }) {
  const [customers, setCustomers] = useState([]);
  const [search, setSearch] = useState('');
  const [duesOnly, setDuesOnly] = useState(false);
  const [form, setForm] = useState({ name: '', phone: '', address: '', gstin: '', notes: '' });
  const [editingId, setEditingId] = useState(null);
  const [ledger, setLedger] = useState(null);
  const [payAmount, setPayAmount] = useState('');
  const [payMethod, setPayMethod] = useState('cash');
  const [payRef, setPayRef] = useState('');

  const loadCustomers = useCallback(async () => {
    const params = new URLSearchParams();
    if (search.trim()) params.set('search', search.trim());
    if (duesOnly) params.set('with_dues_only', 'true');
    setCustomers(await call(`/customers?${params}`));
  }, [call, search, duesOnly]);

  useEffect(() => { loadCustomers().catch(() => {}); }, [loadCustomers]);

  async function saveCustomer(e) {
    e.preventDefault();
    await run(async () => {
      await call(editingId ? `/customers/${editingId}` : '/customers', {
        method: editingId ? 'PATCH' : 'POST',
        body: JSON.stringify(form),
      });
      setForm({ name: '', phone: '', address: '', gstin: '', notes: '' });
      setEditingId(null);
      await loadCustomers();
    }, editingId ? 'Customer updated' : 'Customer added');
  }

  async function openLedger(id) {
    setLedger(await call(`/customers/${id}/ledger`));
  }

  async function recordPayment(e) {
    e.preventDefault();
    if (!ledger) return;
    await run(async () => {
      await call(`/customers/${ledger.customer.id}/payments`, {
        method: 'POST',
        body: JSON.stringify({ amount: Number(payAmount), payment_method: payMethod, reference: payRef || null }),
      });
      setPayAmount(''); setPayRef('');
      await openLedger(ledger.customer.id);
      await loadCustomers();
    }, 'Payment recorded');
  }

  return (
    <div className="page-grid">
      <section className="panel form-panel">
        <div className="panel-head"><div><p className="eyebrow">CUSTOMERS &amp; UDHAAR</p><h2>{editingId ? 'Edit customer' : 'Add customer'}</h2></div></div>
        <form className="form-grid" onSubmit={saveCustomer}>
          <label className="wide">Customer name<input required value={form.name} onChange={(e) => setForm((f) => ({ ...f, name: e.target.value }))} /></label>
          <label>Phone<input value={form.phone} onChange={(e) => setForm((f) => ({ ...f, phone: e.target.value }))} /></label>
          <label>GSTIN (optional)<input value={form.gstin} onChange={(e) => setForm((f) => ({ ...f, gstin: e.target.value }))} /></label>
          <label className="wide">Address<input value={form.address} onChange={(e) => setForm((f) => ({ ...f, address: e.target.value }))} /></label>
          <label className="wide">Notes<input value={form.notes} onChange={(e) => setForm((f) => ({ ...f, notes: e.target.value }))} /></label>
          <button className="button button-primary wide" type="submit">{editingId ? 'Update customer' : 'Save customer'} <span>→</span></button>
          {editingId && <button className="button button-secondary wide" type="button" onClick={() => { setEditingId(null); setForm({ name: '', phone: '', address: '', gstin: '', notes: '' }); }}>Cancel</button>}
        </form>
      </section>
      <section className="panel">
        <div className="panel-head"><div><p className="eyebrow">CREDIT LEDGER</p><h2>Customers &amp; pending dues</h2></div><span className="count-badge">{customers.length}</span></div>
        <div className="table-filter filter-controls-row">
          <input type="search" placeholder="Search name or phone…" value={search} onChange={(e) => setSearch(e.target.value)} />
          <label className="remember-check"><input type="checkbox" checked={duesOnly} onChange={(e) => setDuesOnly(e.target.checked)} /> Pending dues only</label>
        </div>
        <div className="table-wrap">
          <table><thead><tr><th>Customer</th><th>Billed</th><th>Pending due</th><th>Actions</th></tr></thead><tbody>
            {customers.map((c) => <tr key={c.id}><td><strong>{c.name}</strong><small>{c.phone || c.address || 'No contact'}</small></td><td>₹{Number(c.total_billed).toFixed(2)}</td><td><span className={Number(c.balance_due) > 0 ? 'status low' : 'status good'}>₹{Number(c.balance_due).toFixed(2)}</span></td><td className="row-actions"><button type="button" className="row-edit" onClick={() => openLedger(c.id)}>Ledger</button><button type="button" className="row-edit" onClick={() => { setEditingId(c.id); setForm({ name: c.name, phone: c.phone || '', address: c.address || '', gstin: c.gstin || '', notes: c.notes || '' }); }}>Edit</button></td></tr>)}
          </tbody></table>
          {!customers.length && <Empty>No customers found.</Empty>}
        </div>
        {ledger && (
          <div className="barcode-lookup-box">
            <div className="panel-head"><div><p className="eyebrow">CUSTOMER LEDGER</p><h2>{ledger.customer.name} · Due ₹{ledger.balance_due}</h2></div><button type="button" className="row-delete" onClick={() => setLedger(null)}>Close</button></div>
            {Number(ledger.balance_due) > 0 && (
              <form className="form-grid" onSubmit={recordPayment}>
                <label>Receive payment (₹)<input required type="number" step="0.01" min="0.01" max={ledger.balance_due} value={payAmount} onChange={(e) => setPayAmount(e.target.value)} /></label>
                <label>Method<select value={payMethod} onChange={(e) => setPayMethod(e.target.value)}><option value="cash">Cash</option><option value="upi">UPI</option><option value="card">Card</option></select></label>
                <label className="wide">Reference / Note<input value={payRef} onChange={(e) => setPayRef(e.target.value)} placeholder="Optional UPI/receipt note" /></label>
                <button className="button button-primary wide" type="submit">Record credit repayment <span>→</span></button>
              </form>
            )}
            <div className="table-wrap"><table><thead><tr><th>Invoice</th><th>Date</th><th>Total</th><th>Paid</th><th>Due</th></tr></thead><tbody>{ledger.bills.map((b) => <tr key={b.id}><td>{b.invoice_no}</td><td>{b.bill_date}</td><td>₹{b.grand_total}</td><td>₹{b.amount_paid}</td><td>₹{b.balance_due}</td></tr>)}</tbody></table></div>
          </div>
        )}
      </section>
    </div>
  );
}

function StoreSettingsPanel({ settings, account, onSave }) {
  const [form, setForm] = useState({
    store_name: settings?.store_name || 'SHREE SHYAM MEDICAL STORE',
    address: settings?.address || '',
    phone: settings?.phone || '',
    gstin: settings?.gstin || '',
    dl_numbers: settings?.dl_numbers || '',
    pharmacist_name: settings?.pharmacist_name || '',
    pharmacist_qualification: settings?.pharmacist_qualification || '',
    default_tax_mode: settings?.default_tax_mode || 'exclusive',
    invoice_prefix: settings?.invoice_prefix || 'SSM',
    default_terms: settings?.default_terms || '',
  });
  useEffect(() => {
    if (!settings) return;
    setForm({
      store_name: settings.store_name || '',
      address: settings.address || '',
      phone: settings.phone || '',
      gstin: settings.gstin || '',
      dl_numbers: settings.dl_numbers || '',
      pharmacist_name: settings.pharmacist_name || '',
      pharmacist_qualification: settings.pharmacist_qualification || '',
      default_tax_mode: settings.default_tax_mode || 'exclusive',
      invoice_prefix: settings.invoice_prefix || 'SSM',
      default_terms: settings.default_terms || '',
    });
  }, [settings]);
  const isAdmin = account?.role === 'admin';
  const set = (k, v) => setForm((f) => ({ ...f, [k]: v }));
  return (
    <section className="panel form-panel narrow-panel">
      <div className="panel-head">
        <div>
          <p className="eyebrow">SHOP CONFIGURATION</p>
          <h2>Store profile &amp; billing defaults</h2>
          <p className="panel-copy">Saved in MySQL and applied automatically to every new GST invoice.</p>
        </div>
      </div>
      <form className="form-grid" onSubmit={(e) => { e.preventDefault(); onSave({ ...form, gstin: form.gstin || null }); }}>
        <label className="wide">Store name<input required disabled={!isAdmin} value={form.store_name} onChange={(e) => set('store_name', e.target.value)} /></label>
        <label className="wide">Address<input required disabled={!isAdmin} value={form.address} onChange={(e) => set('address', e.target.value)} /></label>
        <label>Contact phones<input required disabled={!isAdmin} value={form.phone} onChange={(e) => set('phone', e.target.value)} /></label>
        <label>Shop GSTIN<input disabled={!isAdmin} value={form.gstin} onChange={(e) => set('gstin', e.target.value)} placeholder="Optional 15-char GSTIN" /></label>
        <label className="wide">Drug licence numbers<input required disabled={!isAdmin} value={form.dl_numbers} onChange={(e) => set('dl_numbers', e.target.value)} /></label>
        <label>Pharmacist name<input required disabled={!isAdmin} value={form.pharmacist_name} onChange={(e) => set('pharmacist_name', e.target.value)} /></label>
        <label>Qualification<input required disabled={!isAdmin} value={form.pharmacist_qualification} onChange={(e) => set('pharmacist_qualification', e.target.value)} /></label>
        <label>Default GST mode<select disabled={!isAdmin} value={form.default_tax_mode} onChange={(e) => set('default_tax_mode', e.target.value)}><option value="exclusive">GST Exclusive (rate + tax)</option><option value="inclusive">GST Inclusive (MRP)</option></select></label>
        <label>Invoice prefix<input required disabled={!isAdmin} maxLength="20" value={form.invoice_prefix} onChange={(e) => set('invoice_prefix', e.target.value)} /></label>
        <label className="wide">Terms &amp; Conditions (one per line)<textarea rows={3} disabled={!isAdmin} value={form.default_terms} onChange={(e) => set('default_terms', e.target.value)} /></label>
        {isAdmin ? <button className="button button-primary wide" type="submit">Save store settings <span>→</span></button>
          : <p className="field-note wide">Only administrators can edit store settings.</p>}
      </form>
    </section>
  );
}

function parseUtcDate(value) {
  if (!value) return new Date(NaN);
  const text = String(value);
  return new Date(/[zZ]|[+-]\d{2}:?\d{2}$/.test(text) ? text : `${text}Z`);
}

function localDateKey(value) {
  return `${value.getFullYear()}-${String(value.getMonth() + 1).padStart(2, '0')}-${String(value.getDate()).padStart(2, '0')}`;
}

function Empty({ children }) { return <div className="empty-state"><span>✳</span><p>{children}</p></div>; }

export default App;
