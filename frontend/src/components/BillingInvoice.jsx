import React, { useEffect, useMemo, useState } from "react";
import "./BillingInvoice.css";

const DEFAULT_SELLER = {
  seller_name: "SHREE SHYAM MEDICAL STORE",
  seller_address: "Bidhauli, Dehradun, Uttarakhand, D.dun",
  seller_phone: "8077646448, 6397119797",
  seller_gstin: "",
  seller_dl_numbers: "UA-DEH-142081 & UA-DEH-142082",
  pharmacist_name: "Drx. LAKKI",
  pharmacist_qualification: "B. PHARMA",
};
const DEFAULT_TERMS = "Goods once sold will not be taken back or exchanged.\nAll disputes subject to Dehradun Jurisdiction only.";

const API_BASE = (import.meta.env.VITE_API_BASE_URL || "/api").replace(/\/$/, "");
const BILL_PAGE_SIZE = 25;

function q2(value) {
  const num = Number(value || 0);
  if (!Number.isFinite(num)) return 0;
  return Math.round((num + Math.sign(num) * Number.EPSILON) * 100) / 100;
}

function localDateInput() {
  const now = new Date();
  return `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, "0")}-${String(now.getDate()).padStart(2, "0")}`;
}

function intToIndianWords(n) {
  if (n === 0) return "Zero";

  const ones = [
    "", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine",
    "Ten", "Eleven", "Twelve", "Thirteen", "Fourteen", "Fifteen", "Sixteen",
    "Seventeen", "Eighteen", "Nineteen",
  ];
  const tens = ["", "", "Twenty", "Thirty", "Forty", "Fifty", "Sixty", "Seventy", "Eighty", "Ninety"];

  const twoDigits = (x) =>
    x < 20 ? ones[x] : `${tens[Math.floor(x / 10)]}${x % 10 ? " " + ones[x % 10] : ""}`;
  const threeDigits = (x) =>
    x >= 100 ? `${ones[Math.floor(x / 100)]} Hundred${x % 100 ? " " + twoDigits(x % 100) : ""}` : twoDigits(x);

  const parts = [];
  const crore = Math.floor(n / 10000000);
  const lakh = Math.floor((n % 10000000) / 100000);
  const thousand = Math.floor((n % 100000) / 1000);
  const rem = n % 1000;

  if (crore) parts.push(`${twoDigits(crore)} Crore`);
  if (lakh) parts.push(`${twoDigits(lakh)} Lakh`);
  if (thousand) parts.push(`${twoDigits(thousand)} Thousand`);
  if (rem) parts.push(threeDigits(rem));

  return parts.join(" ").trim();
}

export function numberToIndianWords(num) {
  const value = Number(num);
  if (!Number.isFinite(value)) return "Zero";
  const sign = value < 0 ? "Minus " : "";
  const totalPaise = Math.round(Math.abs(value) * 100);
  const rupees = Math.floor(totalPaise / 100);
  const paise = totalPaise % 100;
  const rupeeWords = intToIndianWords(rupees);
  if (paise === 0) return `${sign}${rupeeWords}`;
  return `${sign}${rupeeWords} and ${intToIndianWords(paise)} Paise`;
}

export default function BillingInvoice({ canVoid = true }) {
  const [inventory, setInventory] = useState([]);
  const [rows, setRows] = useState([]);
  const [itemSearch, setItemSearch] = useState("");
  const [selectedItemId, setSelectedItemId] = useState("");
  const [billDate, setBillDate] = useState(localDateInput);
  const [invoiceNo, setInvoiceNo] = useState("");
  const [paymentMethod, setPaymentMethod] = useState("cash");
  const [seller, setSeller] = useState(DEFAULT_SELLER);
  const [storeDefaults, setStoreDefaults] = useState({ ...DEFAULT_SELLER, default_tax_mode: "exclusive", default_terms: DEFAULT_TERMS });
  const [sellerEditing, setSellerEditing] = useState(false);
  const [cases, setCases] = useState("0");
  const [crDrNote, setCrDrNote] = useState("");
  const [roundOff, setRoundOff] = useState("0.00");
  const [taxMode, setTaxMode] = useState("exclusive");
  const [isIgst, setIsIgst] = useState(false);
  const [buyerGstin, setBuyerGstin] = useState("");
  const [printFormat, setPrintFormat] = useState("a4");

  const [customers, setCustomers] = useState([]);
  const [selectedCustomerId, setSelectedCustomerId] = useState("");
  const [amountPaidNow, setAmountPaidNow] = useState("0");
  const [printBuyerName, setPrintBuyerName] = useState("");
  const [printBuyerAddress, setPrintBuyerAddress] = useState("");
  const [printDoctorName, setPrintDoctorName] = useState("");

  const [savedBill, setSavedBill] = useState(null);
  const [draftBillId, setDraftBillId] = useState(null);
  const [draftBills, setDraftBills] = useState([]);
  const [billHistory, setBillHistory] = useState([]);
  const [billSearch, setBillSearch] = useState("");
  const [billDateFrom, setBillDateFrom] = useState("");
  const [billDateTo, setBillDateTo] = useState("");
  const [billOffset, setBillOffset] = useState(0);
  const [restockAlerts, setRestockAlerts] = useState([]);
  const [error, setError] = useState("");
  const [saving, setSaving] = useState(false);
  const [returnOpen, setReturnOpen] = useState(false);
  const [returnQtys, setReturnQtys] = useState({});
  const [returnReason, setReturnReason] = useState("");
  const [returning, setReturning] = useState(false);

  const headers = useMemo(() => ({ "Content-Type": "application/json" }), []);

  const fetchNextInvoiceNo = async () => {
    try {
      const res = await fetch(`${API_BASE}/billing/next-invoice-no`, { credentials: "include" });
      if (res.ok) {
        const data = await res.json();
        setInvoiceNo((prev) => prev.trim() ? prev : data.invoice_no);
      }
    } catch {
      // Optional suggestion only; cashier can type any invoice number.
    }
  };

  const fetchInventory = async (searchTerm = itemSearch) => {
    const query = new URLSearchParams({ limit: "1000" });
    if (searchTerm.trim()) query.set("search", searchTerm.trim());
    const invRes = await fetch(`${API_BASE}/billing/inventory?${query}`, { credentials: "include", headers });
    if (!invRes.ok) {
      const body = await invRes.json().catch(() => ({}));
      throw new Error(body.detail || `Backend request failed (${invRes.status}). Sign in again or refresh the page.`);
    }
    setInventory(await invRes.json());
  };

  const loadStoreSettings = async () => {
    try {
      const res = await fetch(`${API_BASE}/settings`, { credentials: "include", headers });
      if (!res.ok) return;
      const cfg = await res.json();
      const nextSeller = {
        seller_name: cfg.store_name || DEFAULT_SELLER.seller_name,
        seller_address: cfg.address || DEFAULT_SELLER.seller_address,
        seller_phone: cfg.phone || DEFAULT_SELLER.seller_phone,
        seller_gstin: cfg.gstin || "",
        seller_dl_numbers: cfg.dl_numbers || DEFAULT_SELLER.seller_dl_numbers,
        pharmacist_name: cfg.pharmacist_name || DEFAULT_SELLER.pharmacist_name,
        pharmacist_qualification: cfg.pharmacist_qualification || DEFAULT_SELLER.pharmacist_qualification,
      };
      setStoreDefaults({
        ...nextSeller,
        default_tax_mode: cfg.default_tax_mode || "exclusive",
        default_terms: cfg.default_terms || DEFAULT_TERMS,
      });
      setSeller((prev) => (savedBill ? prev : nextSeller));
      setTaxMode((prev) => (rows.length === 0 && !savedBill ? (cfg.default_tax_mode || prev) : prev));
    } catch {
      // Fall back to default constants silently if settings unavailable.
    }
  };

  const loadInventoryAndAlerts = async (nextOffset = billOffset) => {
    try {
      const billQuery = new URLSearchParams({ offset: String(nextOffset), limit: String(BILL_PAGE_SIZE) });
      if (billSearch.trim()) billQuery.set("search", billSearch.trim());
      if (billDateFrom) billQuery.set("date_from", billDateFrom);
      if (billDateTo) billQuery.set("date_to", billDateTo);
      const [alertRes, billRes, draftRes, custRes] = await Promise.all([
        fetch(`${API_BASE}/billing/notifications?unread_only=true`, { credentials: "include", headers }),
        fetch(`${API_BASE}/billing/bills?${billQuery}`, { credentials: "include", headers }),
        fetch(`${API_BASE}/billing/bills?status=draft&limit=50`, { credentials: "include", headers }),
        fetch(`${API_BASE}/customers?limit=500`, { credentials: "include", headers }),
      ]);
      for (const response of [alertRes, billRes, draftRes]) {
        if (!response.ok) {
          const body = await response.json().catch(() => ({}));
          throw new Error(body.detail || `Backend request failed (${response.status}). Sign in again or refresh the page.`);
        }
      }
      await fetchInventory(itemSearch);
      setRestockAlerts(await alertRes.json());
      setBillHistory(await billRes.json());
      setDraftBills(await draftRes.json());
      if (custRes.ok) setCustomers(await custRes.json());
    } catch {
      setError("Unable to load inventory from backend API.");
    }
  };

  useEffect(() => {
    loadStoreSettings();
    loadInventoryAndAlerts(0);
    fetchNextInvoiceNo();
  }, []);

  useEffect(() => {
    if (savedBill) return undefined;
    const timer = setTimeout(() => {
      fetchInventory(itemSearch).catch(() => {});
    }, 250);
    return () => clearTimeout(timer);
  }, [itemSearch, savedBill]);

  useEffect(() => {
    const exactName = itemSearch.trim().toLocaleLowerCase();
    const earliestBatch = inventory.find((item) => item.product_name.toLocaleLowerCase() === exactName);
    setSelectedItemId(earliestBatch ? String(earliestBatch.id) : "");
  }, [itemSearch, inventory]);

  const visibleInventory = useMemo(() => {
    const term = itemSearch.trim().toLocaleLowerCase();
    if (!term) return inventory;
    return inventory.filter((item) => `${item.product_name} ${item.brand_name} ${item.batch_no} ${item.barcode || ""}`.toLocaleLowerCase().includes(term));
  }, [inventory, itemSearch]);

  const addInventoryRow = (inv) => {
    setError("");
    if (!inv) return;
    if (rows.some((r) => r.batch_id === inv.id)) {
      setError(`${inv.product_name} (Batch ${inv.batch_no}) is already in this bill.`);
      return;
    }

    const defaultRate = Number(inv.rate || 0) > 0 ? Number(inv.rate) : Number(inv.mrp || 0);
    const sgstPct = Number(inv.sgst_percent || 0);
    const cgstPct = Number(inv.cgst_percent || 0);

    setRows((prev) => [
      ...prev,
      {
        batch_id: inv.id,
        medicine_id: inv.medicine_id,
        product_name: inv.product_name,
        schedule_type: inv.schedule_type || "OTC",
        o_mrp: Number(inv.o_mrp),
        hsn: inv.hsn,
        batch_no: inv.batch_no,
        exp_date: inv.exp_date,
        available_qty: inv.quantity,
        qty: "1",
        free_qty: "0",
        mrp: Number(inv.mrp),
        rate: defaultRate ? String(defaultRate) : "0",
        dis_percent: "0",
        sgst_percent: sgstPct,
        cgst_percent: cgstPct,
        igst_percent: sgstPct + cgstPct,
      },
    ]);
    setSelectedItemId("");
    setItemSearch("");
  };

  const handleAddRow = () => addInventoryRow(inventory.find((item) => String(item.id) === String(selectedItemId)));

  const handleSearchEnter = async (event) => {
    if (event.key !== "Enter") return;
    const term = itemSearch.trim().toLocaleLowerCase();
    if (!term) return;
    let match = inventory.find((item) => item.barcode && item.barcode.toLocaleLowerCase() === term);
    if (!match) {
      try {
        const res = await fetch(`${API_BASE}/billing/inventory?search=${encodeURIComponent(itemSearch.trim())}&limit=50`, { credentials: "include", headers });
        if (res.ok) {
          const fresh = await res.json();
          match = fresh.find((item) => item.barcode && item.barcode.toLocaleLowerCase() === term);
        }
      } catch {
        // Ignore network failure here; existing error banner handles connection issues.
      }
    }
    if (match) {
      event.preventDefault();
      addInventoryRow(match);
    }
  };

  const updateRow = (index, field, value) => {
    setRows((prev) =>
      prev.map((row, i) => (i === index ? { ...row, [field]: value } : row))
    );
  };

  const removeRow = (index) => {
    setRows((prev) => prev.filter((_, i) => i !== index));
  };

  const handleFefoSplit = async (rowIndex) => {
    const row = rows[rowIndex];
    if (!row?.medicine_id) return;
    const desiredQty = Number(row.qty || 0);
    if (!Number.isInteger(desiredQty) || desiredQty <= 0) return;
    setError("");
    try {
      const res = await fetch(`${API_BASE}/billing/allocate`, {
        method: "POST",
        credentials: "include",
        headers,
        body: JSON.stringify({ medicine_id: row.medicine_id, qty: desiredQty }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Could not allocate across batches.");
      const replacementRows = data.map((alloc) => ({
        batch_id: alloc.batch_id,
        medicine_id: alloc.medicine_id,
        product_name: alloc.product_name,
        o_mrp: Number(alloc.o_mrp),
        hsn: alloc.hsn,
        batch_no: alloc.batch_no,
        exp_date: alloc.exp_date,
        available_qty: alloc.available_qty,
        qty: String(alloc.allocated_qty),
        free_qty: "0",
        mrp: Number(alloc.mrp),
        rate: Number(row.rate) > 0 ? String(row.rate) : String(Number(alloc.rate || alloc.mrp || 0)),
        dis_percent: String(row.dis_percent || "0"),
        sgst_percent: Number(alloc.sgst_percent),
        cgst_percent: Number(alloc.cgst_percent),
        igst_percent: Number(alloc.sgst_percent) + Number(alloc.cgst_percent),
      }));
      setRows((prev) => {
        const otherBatchIds = new Set(replacementRows.map((r) => r.batch_id));
        const kept = prev.filter((_, idx) => idx !== rowIndex && !otherBatchIds.has(prev[idx].batch_id));
        return [...kept.slice(0, rowIndex), ...replacementRows, ...kept.slice(rowIndex)];
      });
    } catch (e) {
      setError(e.message || "Could not split quantity across batches.");
    }
  };

  const calculations = useMemo(() => {
    if (savedBill && savedBill.status !== "draft") {
      const slabMap = {};
      for (const s of savedBill.gst_summary || []) {
        slabMap[s.slab_label] = {
          taxable: Number(s.taxable_total),
          sch: Number(s.scheme || 0),
          disc: Number(s.discount),
          sgst: Number(s.sgst),
          cgst: Number(s.cgst),
          igst: Number(s.igst || 0),
        };
      }
      const computedRows = (savedBill.items || []).map((item) => ({
        batch_id: item.batch_id,
        product_name: item.product_name,
        o_mrp: Number(item.o_mrp),
        hsn: item.hsn,
        batch_no: item.batch_no,
        exp_date: item.exp_date,
        available_qty: item.qty + item.free_qty,
        qty: item.qty,
        free_qty: item.free_qty,
        mrp: Number(item.mrp),
        rate: Number(item.rate),
        dis_percent: Number(item.dis_percent),
        sgst_percent: Number(item.sgst_percent),
        cgst_percent: Number(item.cgst_percent),
        igst_percent: Number(item.igst_percent || 0),
        amount: Number(item.amount),
      }));
      const totalRefunded = q2((savedBill.returns || []).reduce((acc, r) => acc + Number(r.refund_amount || 0), 0));
      return {
        computedRows,
        slabMap,
        subtotal: Number(savedBill.subtotal),
        totalDiscount: Number(savedBill.total_discount),
        sgstPayable: Number(savedBill.sgst_payable),
        cgstPayable: Number(savedBill.cgst_payable),
        igstPayable: Number(savedBill.igst_payable || 0),
        roundOff: Number(savedBill.round_off || 0),
        grandTotal: Number(savedBill.grand_total),
        totalRefunded,
        netAfterReturns: q2(Number(savedBill.grand_total) - totalRefunded),
      };
    }

    const slabMap = {
      "GST 5.00": { taxable: 0, sch: 0, disc: 0, sgst: 0, cgst: 0, igst: 0 },
      "GST 12.00": { taxable: 0, sch: 0, disc: 0, sgst: 0, cgst: 0, igst: 0 },
      "GST 18.00": { taxable: 0, sch: 0, disc: 0, sgst: 0, cgst: 0, igst: 0 },
      "GST 28.00": { taxable: 0, sch: 0, disc: 0, sgst: 0, cgst: 0, igst: 0 },
      "EXPT. GST": { taxable: 0, sch: 0, disc: 0, sgst: 0, cgst: 0, igst: 0 },
    };

    let subtotal = 0;
    let totalDiscount = 0;
    let sgstPayable = 0;
    let cgstPayable = 0;
    let igstPayable = 0;

    const computedRows = rows.map((row) => {
      const qty = Number(row.qty || 0);
      const rate = Number(row.rate || 0);
      const discountPercent = Number(row.dis_percent || 0);
      const sgstPct = isIgst ? 0 : Number(row.sgst_percent || 0);
      const cgstPct = isIgst ? 0 : Number(row.cgst_percent || 0);
      const igstPct = isIgst
        ? Number(row.igst_percent !== undefined && row.igst_percent !== "" ? row.igst_percent : (Number(row.sgst_percent || 0) + Number(row.cgst_percent || 0)))
        : 0;
      const totalGstRate = isIgst ? igstPct : (sgstPct + cgstPct);

      const gross = qty * rate;
      const discAmt = q2((gross * discountPercent) / 100);
      const netAfterDisc = q2(gross - discAmt);

      let amount = netAfterDisc;
      let sgstAmt = 0;
      let cgstAmt = 0;
      let igstAmt = 0;

      if (taxMode === "inclusive" && totalGstRate > 0) {
        amount = q2((netAfterDisc * 100) / (100 + totalGstRate));
        const totalTax = q2(netAfterDisc - amount);
        if (isIgst) {
          igstAmt = totalTax;
        } else {
          sgstAmt = q2((totalTax * sgstPct) / totalGstRate);
          cgstAmt = q2(totalTax - sgstAmt);
        }
      } else {
        sgstAmt = q2((amount * sgstPct) / 100);
        cgstAmt = q2((amount * cgstPct) / 100);
        igstAmt = q2((amount * igstPct) / 100);
      }

      subtotal = q2(subtotal + amount);
      totalDiscount = q2(totalDiscount + discAmt);
      sgstPayable = q2(sgstPayable + sgstAmt);
      cgstPayable = q2(cgstPayable + cgstAmt);
      igstPayable = q2(igstPayable + igstAmt);

      let slabKey = "EXPT. GST";
      if (totalGstRate === 5) slabKey = "GST 5.00";
      else if (totalGstRate === 12) slabKey = "GST 12.00";
      else if (totalGstRate === 18) slabKey = "GST 18.00";
      else if (totalGstRate === 28) slabKey = "GST 28.00";

      slabMap[slabKey].taxable = q2(slabMap[slabKey].taxable + amount);
      slabMap[slabKey].disc = q2(slabMap[slabKey].disc + discAmt);
      slabMap[slabKey].sgst = q2(slabMap[slabKey].sgst + sgstAmt);
      slabMap[slabKey].cgst = q2(slabMap[slabKey].cgst + cgstAmt);
      slabMap[slabKey].igst = q2(slabMap[slabKey].igst + igstAmt);

      return { ...row, sgst_percent: sgstPct, cgst_percent: cgstPct, igst_percent: igstPct, amount };
    });

    const rOff = q2(roundOff);
    const grandTotal = q2(subtotal + sgstPayable + cgstPayable + igstPayable + q2(crDrNote) + rOff);
    return {
      computedRows, slabMap, subtotal, totalDiscount, sgstPayable, cgstPayable, igstPayable,
      roundOff: rOff, grandTotal, totalRefunded: 0, netAfterReturns: grandTotal,
    };
  }, [rows, crDrNote, roundOff, taxMode, isIgst, savedBill]);

  const buildBillPayload = (overrideInvoiceNo = null) => ({
    invoice_no: (overrideInvoiceNo ?? invoiceNo).trim(),
    ...Object.fromEntries(Object.entries(seller).map(([key, value]) => [key, (value || "").trim()])),
    seller_gstin: (seller.seller_gstin || "").trim() || null,
    customer_id: selectedCustomerId ? Number(selectedCustomerId) : null,
    customer_name: printBuyerName.trim() || null,
    customer_address: printBuyerAddress.trim() || null,
    doctor_name: printDoctorName.trim() || null,
    buyer_gstin: buyerGstin.trim() || null,
    bill_date: billDate,
    cases: Number(cases || 0),
    tax_mode: taxMode,
    is_igst: isIgst,
    cr_dr_note: Number(crDrNote || 0),
    round_off: Number(roundOff || 0),
    payment_method: paymentMethod,
    amount_paid: paymentMethod === "credit" ? Number(amountPaidNow || 0) : null,
    draft_bill_id: draftBillId,
    items: rows.map((r) => ({
      batch_id: r.batch_id,
      qty: Number(r.qty),
      free_qty: Number(r.free_qty || 0),
      rate: Number(r.rate),
      dis_percent: Number(r.dis_percent || 0),
      sgst_percent: isIgst ? 0 : Number(r.sgst_percent || 0),
      cgst_percent: isIgst ? 0 : Number(r.cgst_percent || 0),
      igst_percent: isIgst ? Number(r.igst_percent || 0) : 0,
    })),
  });

  const handleAutoRoundOff = () => {
    const baseTotal = q2(calculations.subtotal + calculations.sgstPayable + calculations.cgstPayable + calculations.igstPayable + q2(crDrNote));
    const rounded = Math.round(baseTotal);
    setRoundOff(q2(rounded - baseTotal).toFixed(2));
  };

  const handleHoldDraft = async () => {
    setError("");
    if (rows.length === 0) {
      setError("Add at least one medicine before holding a bill.");
      return;
    }
    const invalidDraftRow = rows.find((row) => !Number.isInteger(Number(row.qty)) || Number(row.qty) < 1 ||
      row.rate === "" || !Number.isFinite(Number(row.rate)) || Number(row.rate) < 0);
    if (invalidDraftRow) {
      setError("Enter valid quantity and rate for every item before holding a bill.");
      return;
    }
    const draftNo = `DRAFT-${Date.now().toString().slice(-6)}`;
    setSaving(true);
    try {
      const res = await fetch(`${API_BASE}/billing/bills/draft`, {
        method: "POST",
        credentials: "include",
        headers,
        body: JSON.stringify(buildBillPayload(draftNo)),
      });
      const data = await res.json();
      if (!res.ok) {
        setError(data.detail || "Could not hold bill.");
        return;
      }
      handleNewBill();
      await loadInventoryAndAlerts();
    } catch {
      setError("Network error while holding draft bill.");
    } finally {
      setSaving(false);
    }
  };

  const handleDiscardDraft = async (id) => {
    setError("");
    try {
      const res = await fetch(`${API_BASE}/billing/bills/${id}/draft`, {
        method: "DELETE",
        credentials: "include",
        headers,
      });
      if (!res.ok) {
        const body = await res.json().catch(() => ({}));
        throw new Error(body.detail || "Could not discard draft.");
      }
      if (draftBillId === id) handleNewBill();
      await loadInventoryAndAlerts();
    } catch (e) {
      setError(e.message);
    }
  };

  const handleSaveBill = async () => {
    setError("");
    if (rows.length === 0) {
      setError("Add at least one medicine before saving the bill.");
      return;
    }
    const missingSellerField = Object.entries({ invoice_no: invoiceNo, ...seller }).find(
      ([key, value]) => key !== "seller_gstin" && !String(value || "").trim(),
    );
    if (missingSellerField) {
      setError(`Enter ${missingSellerField[0].replaceAll("_", " ")} before saving this invoice.`);
      return;
    }
    if (cases === "" || !Number.isInteger(Number(cases)) || Number(cases) < 0) {
      setError("Enter the number of cases (use 0 when there are none). ");
      return;
    }
    const invalidRow = rows.find((row) => !Number.isInteger(Number(row.qty)) || Number(row.qty) < 1 ||
      !Number.isInteger(Number(row.free_qty || 0)) || Number(row.free_qty || 0) < 0 ||
      Number(row.qty) + Number(row.free_qty || 0) > row.available_qty || row.rate === "" || !Number.isFinite(Number(row.rate)) ||
      Number(row.rate) < 0 || Number(row.dis_percent || 0) < 0 || Number(row.dis_percent || 0) > 100);
    if (invalidRow) {
      setError("Enter a valid quantity and sale rate for every medicine; quantities must be available in the selected batch (or use Split FEFO).");
      return;
    }
    if (crDrNote !== "" && !Number.isFinite(Number(crDrNote))) {
      setError("Enter a valid CR/DR note amount or leave it blank.");
      return;
    }

    setSaving(true);
    try {
      const res = await fetch(`${API_BASE}/billing/bills`, {
        method: "POST",
        credentials: "include",
        headers,
        body: JSON.stringify(buildBillPayload()),
      });

      const data = await res.json();
      if (!res.ok) {
        setError(data.detail || "Failed to save bill.");
        return;
      }

      setSavedBill(data);
      setDraftBillId(null);
      setCrDrNote(String(data.cr_dr_note));
      setRoundOff(String(data.round_off || "0.00"));
      setSellerEditing(false);
      await loadInventoryAndAlerts();
    } catch {
      setError("Network error while saving bill.");
    } finally {
      setSaving(false);
    }
  };

  const handleOpenBill = async (billId) => {
    setError("");
    try {
      const res = await fetch(`${API_BASE}/billing/bills/${billId}`, { credentials: "include", headers });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Could not open this saved invoice.");
      const isDraft = data.status === "draft";
      setSavedBill(isDraft ? null : data);
      setDraftBillId(isDraft ? data.id : null);
      setReturnOpen(false);
      setReturnQtys({});
      setReturnReason("");
      if (isDraft) {
        setInvoiceNo("");
        fetchNextInvoiceNo();
      } else {
        setInvoiceNo(data.invoice_no);
      }
      setBillDate(data.bill_date);
      setPaymentMethod(data.payment_method || "cash");
      setCases(String(data.cases));
      setTaxMode(data.tax_mode || "exclusive");
      setIsIgst(Boolean(data.is_igst));
      setBuyerGstin(data.buyer_gstin || "");
      setCrDrNote(String(data.cr_dr_note));
      setRoundOff(String(data.round_off || "0.00"));
      setSeller({
        seller_name: data.seller_name || storeDefaults.seller_name,
        seller_address: data.seller_address || storeDefaults.seller_address,
        seller_phone: data.seller_phone || storeDefaults.seller_phone,
        seller_gstin: data.seller_gstin ?? storeDefaults.seller_gstin ?? "",
        seller_dl_numbers: data.seller_dl_numbers || storeDefaults.seller_dl_numbers,
        pharmacist_name: data.pharmacist_name || storeDefaults.pharmacist_name,
        pharmacist_qualification: data.pharmacist_qualification || storeDefaults.pharmacist_qualification,
      });
      setSellerEditing(false);
      const stockByBatch = Object.fromEntries(inventory.map((inv) => [inv.id, inv.quantity]));
      setRows(data.items.map((item) => ({
        batch_id: item.batch_id,
        medicine_id: inventory.find((inv) => inv.id === item.batch_id)?.medicine_id,
        product_name: item.product_name,
        o_mrp: Number(item.o_mrp),
        hsn: item.hsn,
        batch_no: item.batch_no,
        exp_date: item.exp_date,
        available_qty: isDraft ? (stockByBatch[item.batch_id] ?? item.qty + item.free_qty) : (item.qty + item.free_qty),
        qty: item.qty,
        free_qty: item.free_qty,
        mrp: Number(item.mrp),
        rate: Number(item.rate),
        dis_percent: Number(item.dis_percent),
        sgst_percent: Number(item.sgst_percent),
        cgst_percent: Number(item.cgst_percent),
        igst_percent: Number(item.igst_percent || 0),
      })));
      setSelectedCustomerId(data.customer_id ? String(data.customer_id) : "");
      setAmountPaidNow(String(data.amount_paid || "0"));
      setPrintBuyerName(data.customer_name_snapshot || "");
      setPrintBuyerAddress("");
      setPrintDoctorName(data.doctor_name || "");
    } catch (e) {
      setError(e.message || "Could not open this saved invoice.");
    }
  };

  const handleDismissAlert = async (alertId) => {
    await fetch(`${API_BASE}/billing/notifications/${alertId}/read`, {
      method: "PATCH",
      credentials: "include",
      headers,
    });
    setRestockAlerts((prev) => prev.filter((a) => a.id !== alertId));
  };

  const handleCancelBill = async () => {
    if (!savedBill || savedBill.status === "voided") return;
    const reason = window.prompt("Why is this bill being cancelled? This will restore its stock.");
    if (!reason || reason.trim().length < 3) return;
    try {
      const response = await fetch(`${API_BASE}/billing/bills/${savedBill.id}/void?reason=${encodeURIComponent(reason.trim())}`, {
        method: "POST", credentials: "include", headers,
      });
      const data = await response.json();
      if (!response.ok) throw new Error(data.detail || "Could not cancel this bill.");
      setSavedBill(data);
      await loadInventoryAndAlerts();
    } catch (e) {
      setError(e.message || "Could not cancel this bill.");
    }
  };

  const handleSubmitReturn = async (event) => {
    event.preventDefault();
    if (!savedBill || savedBill.status !== "completed") return;
    const items = Object.entries(returnQtys)
      .map(([bill_item_id, qty]) => ({ bill_item_id: Number(bill_item_id), qty: Number(qty) }))
      .filter((entry) => Number.isInteger(entry.qty) && entry.qty > 0);
    if (!items.length) {
      setError("Enter a return quantity for at least one item.");
      return;
    }
    if (returnReason.trim().length < 3) {
      setError("Enter a return reason (at least 3 characters).");
      return;
    }
    setReturning(true);
    setError("");
    try {
      const res = await fetch(`${API_BASE}/billing/bills/${savedBill.id}/returns`, {
        method: "POST",
        credentials: "include",
        headers,
        body: JSON.stringify({ reason: returnReason.trim(), items }),
      });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Could not record partial return.");
      setSavedBill(data);
      setReturnOpen(false);
      setReturnQtys({});
      setReturnReason("");
      await loadInventoryAndAlerts();
    } catch (e) {
      setError(e.message || "Could not record partial return.");
    } finally {
      setReturning(false);
    }
  };

  const handleNewBill = () => {
    setSavedBill(null);
    setDraftBillId(null);
    setReturnOpen(false);
    setReturnQtys({});
    setReturnReason("");
    setRows([]);
    setInvoiceNo("");
    setPaymentMethod("cash");
    setTaxMode(storeDefaults.default_tax_mode || "exclusive");
    setIsIgst(false);
    setBuyerGstin("");
    setSeller({
      seller_name: storeDefaults.seller_name,
      seller_address: storeDefaults.seller_address,
      seller_phone: storeDefaults.seller_phone,
      seller_gstin: storeDefaults.seller_gstin || "",
      seller_dl_numbers: storeDefaults.seller_dl_numbers,
      pharmacist_name: storeDefaults.pharmacist_name,
      pharmacist_qualification: storeDefaults.pharmacist_qualification,
    });
    setSellerEditing(false);
    setBillDate(localDateInput());
    setSelectedCustomerId("");
    setAmountPaidNow("0");
    setPrintBuyerName("");
    setPrintBuyerAddress("");
    setPrintDoctorName("");
    setCrDrNote("");
    setRoundOff("0.00");
    setCases("0");
    setError("");
    fetchNextInvoiceNo();
  };

  return (
    <div className="billing-wrapper">
      {draftBills.length > 0 && (
        <section className="saved-bills-panel draft-bills-panel no-print">
          <strong>Held bills ({draftBills.length})</strong>
          <div className="saved-bills-list">
            {draftBills.map((draft) => (
              <span key={draft.id} className="draft-pill">
                <button type="button" onClick={() => handleOpenBill(draft.id)}>
                  {draft.invoice_no} · {draft.bill_date} · ₹{Number(draft.grand_total).toFixed(2)} {draftBillId === draft.id ? "(Editing)" : ""}
                </button>
                <button type="button" className="draft-discard" title="Discard draft" onClick={() => handleDiscardDraft(draft.id)}>×</button>
              </span>
            ))}
          </div>
        </section>
      )}
      <section className="saved-bills-panel no-print">
        <strong>Saved invoices</strong>
        <div className="saved-bills-filters">
          <input aria-label="Search invoices or items" placeholder="Invoice or medicine" value={billSearch} onChange={(e) => setBillSearch(e.target.value)} />
          <input aria-label="Bills from date" type="date" value={billDateFrom} onChange={(e) => setBillDateFrom(e.target.value)} />
          <input aria-label="Bills to date" type="date" value={billDateTo} onChange={(e) => setBillDateTo(e.target.value)} />
          <button type="button" onClick={() => { setBillOffset(0); loadInventoryAndAlerts(0); }}>Find bills</button>
        </div>
        {billHistory.length ? <>
          <div className="saved-bills-list">{billHistory.map((bill) => (
            <button type="button" key={bill.id} onClick={() => handleOpenBill(bill.id)}>
              {bill.invoice_no} · {bill.bill_date} · ₹{Number(bill.grand_total).toFixed(2)} · {(bill.payment_method || "cash").toUpperCase()} · {bill.status === "voided" ? "Cancelled" : "Saved"}
            </button>
          ))}</div>
          {(billOffset > 0 || billHistory.length === BILL_PAGE_SIZE) && (
            <div className="saved-bills-pager">
              <button type="button" disabled={billOffset === 0} onClick={() => { const next = Math.max(0, billOffset - BILL_PAGE_SIZE); setBillOffset(next); loadInventoryAndAlerts(next); }}>← Prev</button>
              <button type="button" disabled={billHistory.length < BILL_PAGE_SIZE} onClick={() => { const next = billOffset + BILL_PAGE_SIZE; setBillOffset(next); loadInventoryAndAlerts(next); }}>Next →</button>
            </div>
          )}
        </> : <small>No matching invoices.</small>}
      </section>
      {/* Live Restock Notification Banner (Hidden when printing) */}
      {restockAlerts.length > 0 && (
        <div className="restock-alerts-panel no-print">
          <strong>Low Stock / Restock Notifications ({restockAlerts.length})</strong>
          <ul>
            {restockAlerts.map((alert) => (
              <li key={alert.id}>
                <span>{alert.message}</span>
                <button type="button" onClick={() => handleDismissAlert(alert.id)}>
                  Dismiss
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}

      {/* Medicine Selector Toolbar (Hidden when printing) */}
      <div className="billing-toolbar no-print">
        <input
          type="search"
          placeholder="Search medicine or scan barcode"
          aria-label="Search medicine or scan barcode"
          value={itemSearch}
          onChange={(e) => setItemSearch(e.target.value)}
          onKeyDown={handleSearchEnter}
          disabled={Boolean(savedBill)}
        />
        <select
          aria-label="Select medicine and batch"
          value={selectedItemId}
          onChange={(e) => setSelectedItemId(e.target.value)}
          disabled={Boolean(savedBill)}
        >
          <option value="">-- Select Medicine &amp; Batch --</option>
          {visibleInventory.map((item) => (
            <option key={item.id} value={item.id}>
              {item.product_name} | Batch: {item.batch_no} | Exp: {item.exp_date} | Stock: {item.quantity}
            </option>
          ))}
        </select>
        {itemSearch.trim() && visibleInventory.some((item) => item.product_name.toLocaleLowerCase() === itemSearch.trim().toLocaleLowerCase()) && (
          <small className="batch-suggestion-note">Earliest-expiring available batch selected. Choose another batch from the list if needed.</small>
        )}
        <button type="button" onClick={handleAddRow} disabled={!selectedItemId || Boolean(savedBill)}>
          + Add Item
        </button>
        <select
          aria-label="Payment method"
          value={paymentMethod}
          onChange={(e) => setPaymentMethod(e.target.value)}
          disabled={Boolean(savedBill)}
          className="payment-select"
        >
          <option value="cash">Cash</option>
          <option value="upi">UPI</option>
          <option value="card">Card</option>
          <option value="credit">Credit</option>
        </select>
        <select
          aria-label="Tax calculation mode"
          value={taxMode}
          onChange={(e) => setTaxMode(e.target.value)}
          disabled={Boolean(savedBill)}
          className="payment-select"
        >
          <option value="exclusive">GST Exclusive</option>
          <option value="inclusive">GST Inclusive (MRP)</option>
        </select>
        <select
          aria-label="GST type"
          value={isIgst ? "igst" : "sgst_cgst"}
          onChange={(e) => setIsIgst(e.target.value === "igst")}
          disabled={Boolean(savedBill)}
          className="payment-select"
        >
          <option value="sgst_cgst">SGST + CGST</option>
          <option value="igst">IGST (Interstate)</option>
        </select>
        <select
          aria-label="Print layout"
          value={printFormat}
          onChange={(e) => setPrintFormat(e.target.value)}
          className="payment-select"
        >
          <option value="a4">A4 GST Invoice</option>
          <option value="thermal">80mm Receipt</option>
        </select>
        {!savedBill ? (
          <>
            <button type="button" onClick={handleHoldDraft} disabled={saving || rows.length === 0}>
              Hold Bill
            </button>
            <button type="button" className="btn-primary" onClick={handleSaveBill} disabled={saving}>
              {saving ? "Saving..." : "Save Bill & Update Stock"}
            </button>
          </>
        ) : savedBill.status === "voided" ? (
          <>
            <strong role="status">Cancelled · stock restored</strong>
            <button type="button" onClick={handleNewBill}>New Bill</button>
          </>
        ) : (
          <>
            {canVoid && !(savedBill.returns && savedBill.returns.length > 0) && (
              <button type="button" onClick={handleCancelBill}>Cancel Bill</button>
            )}
            <button type="button" onClick={() => setReturnOpen((open) => !open)}>
              {returnOpen ? "Close Return" : "Return Items"}
            </button>
            <button type="button" className="btn-primary" onClick={() => window.print()}>
              Print Invoice
            </button>
            <button type="button" onClick={handleNewBill}>
              New Bill
            </button>
          </>
        )}
      </div>

      {savedBill && returnOpen && savedBill.status === "completed" && (
        <form className="return-panel no-print" onSubmit={handleSubmitReturn}>
          <strong>Record Partial Return for {savedBill.invoice_no}</strong>
          <div className="return-items-grid">
            {savedBill.items.map((item) => {
              const remaining = item.qty - (item.returned_qty || 0);
              return (
                <label key={item.id} className="return-item-row">
                  <span>{item.product_name} (Batch {item.batch_no}) · Sold {item.qty}, Returned {item.returned_qty || 0}</span>
                  <input
                    type="number"
                    min="0"
                    max={remaining}
                    disabled={remaining <= 0}
                    placeholder={`Max ${remaining}`}
                    value={returnQtys[item.id] ?? ""}
                    onChange={(e) => setReturnQtys((prev) => ({ ...prev, [item.id]: e.target.value }))}
                  />
                </label>
              );
            })}
          </div>
          <div className="return-actions-row">
            <input
              type="text"
              required
              minLength={3}
              placeholder="Reason for return (e.g. Unopened strip returned)"
              value={returnReason}
              onChange={(e) => setReturnReason(e.target.value)}
            />
            <button type="submit" className="btn-primary" disabled={returning}>
              {returning ? "Recording..." : "Record Return & Restore Stock"}
            </button>
          </div>
        </form>
      )}

      {savedBill && savedBill.returns && savedBill.returns.length > 0 && (
        <div className="return-history-note no-print">
          <strong>Recorded returns on {savedBill.invoice_no}:</strong>{" "}
          {savedBill.returns.map((r) => `₹${Number(r.refund_amount).toFixed(2)} (${r.reason})`).join(" · ")}
        </div>
      )}

      {inventory.length === 0 && !error && (
        <div className="billing-empty-help no-print" role="status">
          <strong>No saleable stock is loaded yet.</strong>
          <span>Add the medicine in Inventory, then record its batch in Receive stock. It will appear here for billing once it has positive, unexpired quantity.</span>
        </div>
      )}

      {error && <div className="billing-error no-print">{error}</div>}

      {!savedBill && <div className="seller-details-toggle no-print">
        <span>Using the fixed shop details from your bill format.</span>
        <button type="button" onClick={() => setSellerEditing((editing) => !editing)}>
          {sellerEditing ? "Finish editing shop details" : "Edit shop details for this bill"}
        </button>
      </div>}

      {/* ================================================================= */}
      {/* Owner-provided GST invoice layout */}
      {/* (No QR Code as requested)                                         */}
      {/* ================================================================= */}
      <div className={`invoice-sheet${printFormat === "thermal" ? " thermal-mode" : ""}`}>
        <div className="invoice-top-strip">
          <span className="pharmacist-tag">
            {seller.pharmacist_name} ({seller.pharmacist_qualification})
          </span>
          <span className="invoice-title-label">{isIgst ? "IGST TAX INVOICE" : "GST INVOICE"} ({taxMode === "inclusive" ? "MRP Incl." : "Tax Excl."})</span>
          <span className="buyer-copy-label">Original for Buyer</span>
        </div>

        <div className="invoice-store-header">
          {sellerEditing ? <input className="seller-entry seller-name" aria-label="Shop name" value={seller.seller_name} onChange={(e) => setSeller((p) => ({ ...p, seller_name: e.target.value }))} /> : <h1>{seller.seller_name}</h1>}
          <p>{sellerEditing ? <input className="seller-entry" aria-label="Shop address" value={seller.seller_address} onChange={(e) => setSeller((p) => ({ ...p, seller_address: e.target.value }))} /> : seller.seller_address}</p>
          <p>Cont.: {sellerEditing ? <input className="seller-entry" aria-label="Shop phone" value={seller.seller_phone} onChange={(e) => setSeller((p) => ({ ...p, seller_phone: e.target.value }))} /> : seller.seller_phone}</p>
        </div>

        <div className="invoice-license-strip">
          <span>
            <strong>DL.No. :</strong> {sellerEditing ? <input className="seller-entry seller-strip-input" aria-label="Drug licence numbers" value={seller.seller_dl_numbers} onChange={(e) => setSeller((p) => ({ ...p, seller_dl_numbers: e.target.value }))} /> : seller.seller_dl_numbers}
            {(sellerEditing || seller.seller_gstin) && <> · <strong>GSTIN :</strong> {sellerEditing ? <input className="seller-entry seller-strip-input" aria-label="Shop GSTIN" placeholder="Optional GSTIN" value={seller.seller_gstin || ""} onChange={(e) => setSeller((p) => ({ ...p, seller_gstin: e.target.value }))} /> : seller.seller_gstin}</>}
          </span>
          <span>
            <strong>Pharmacist :</strong> {sellerEditing ? <><input className="seller-entry seller-strip-input" aria-label="Pharmacist name" value={seller.pharmacist_name} onChange={(e) => setSeller((p) => ({ ...p, pharmacist_name: e.target.value }))} /><input className="seller-entry seller-strip-input" aria-label="Pharmacist qualification" value={seller.pharmacist_qualification} onChange={(e) => setSeller((p) => ({ ...p, pharmacist_qualification: e.target.value }))} /></> : `${seller.pharmacist_name}, ${seller.pharmacist_qualification}`}
          </span>
        </div>

        <div className="invoice-meta-grid">
          <div className="meta-left">
            {!savedBill && customers.length > 0 && (
              <div className="meta-line no-print">
                <label>Saved Customer:</label>
                <select
                  aria-label="Select saved customer"
                  value={selectedCustomerId}
                  onChange={(e) => {
                    const id = e.target.value;
                    setSelectedCustomerId(id);
                    const c = customers.find((x) => String(x.id) === id);
                    if (c) {
                      setPrintBuyerName(c.name);
                      setPrintBuyerAddress([c.address, c.phone].filter(Boolean).join(" · "));
                      if (c.gstin) setBuyerGstin(c.gstin);
                    }
                  }}
                >
                  <option value="">Walk-in / New customer</option>
                  {customers.map((c) => (
                    <option key={c.id} value={c.id}>{c.name}{c.phone ? ` (${c.phone})` : ""}{Number(c.balance_due) > 0 ? ` · Due ₹${c.balance_due}` : ""}</option>
                  ))}
                </select>
              </div>
            )}
            <div className="meta-line">
              <label>Customer Name:</label>
              <input
                type="text"
                placeholder={paymentMethod === "credit" ? "Required for Credit bill" : "(Optional — required for Credit / Sch H1)"}
                value={printBuyerName}
                disabled={Boolean(savedBill)}
                onChange={(e) => { setSelectedCustomerId(""); setPrintBuyerName(e.target.value); }}
              />
            </div>
            <div className="meta-line">
              <label>Address / Mob.:</label>
              <input
                type="text"
                placeholder="(Optional)"
                value={printBuyerAddress}
                disabled={Boolean(savedBill)}
                onChange={(e) => setPrintBuyerAddress(e.target.value)}
              />
            </div>
            <div className="meta-line">
              <label>Prescribed By:</label>
              <input
                type="text"
                placeholder="(Required for Schedule H1/X drugs)"
                value={printDoctorName}
                disabled={Boolean(savedBill)}
                onChange={(e) => setPrintDoctorName(e.target.value)}
              />
            </div>
            {paymentMethod === "credit" && (
              <div className="meta-line no-print">
                <label>Paid Upfront (₹):</label>
                <input
                  type="number"
                  min="0"
                  step="0.01"
                  value={amountPaidNow}
                  disabled={Boolean(savedBill)}
                  onChange={(e) => setAmountPaidNow(e.target.value)}
                />
              </div>
            )}
            {(isIgst || buyerGstin) && (
              <div className="meta-line">
                <label>Buyer GSTIN:</label>
                <input
                  type="text"
                  placeholder="Optional B2B GSTIN"
                  value={buyerGstin}
                  disabled={Boolean(savedBill)}
                  onChange={(e) => setBuyerGstin(e.target.value)}
                />
              </div>
            )}
          </div>

          <div className="meta-right">
            <div className="meta-line">
              <strong>Invoice No. :</strong>
              <input type="text" aria-label="Invoice number" placeholder="Enter invoice number" value={invoiceNo} onChange={(e) => setInvoiceNo(e.target.value)} disabled={Boolean(savedBill)} required />
            </div>
            <div className="meta-line">
              <strong>Date :</strong>
              <input
                type="date"
                value={billDate}
                onChange={(e) => setBillDate(e.target.value)}
                disabled={Boolean(savedBill)}
              />
            </div>
            <div className="meta-line">
              <strong>Cases :</strong>
              <input
                type="number"
                min="0"
                value={cases}
                onChange={(e) => setCases(e.target.value)}
                disabled={Boolean(savedBill)}
                className="tiny-input"
              />
            </div>
          </div>
        </div>

        {/* Exact Royal Pharma Distributor Tabular Columns */}
        <table className="invoice-items-table">
          <thead>
            <tr>
              <th>SNo.</th>
              <th>PRODUCT NAME</th>
              <th>O.MRP</th>
              <th>HSN</th>
              <th>BATCH</th>
              <th>EXP.</th>
              <th>QTY.</th>
              <th>FREE</th>
              <th>M.R.P.</th>
              <th>RATE</th>
              <th>DIS%</th>
              {isIgst ? <th>IGST%</th> : <><th>SGST%</th><th>CGST%</th></>}
              <th>Amount</th>
              <th className="no-print">Act</th>
            </tr>
          </thead>
          <tbody>
            {calculations.computedRows.length === 0 ? (
              <tr>
                <td colSpan={isIgst ? 14 : 15} className="empty-row">
                  Select a medicine above to start billing.
                </td>
              </tr>
            ) : (
              calculations.computedRows.map((row, idx) => (
              <tr key={row.batch_id}>
                  <td>{idx + 1}</td>
                  <td className="text-left">
                    {row.product_name}
                    {!savedBill && Number(row.qty || 0) + Number(row.free_qty || 0) > row.available_qty && row.medicine_id && (
                      <div className="no-print">
                        <button type="button" className="split-fefo-btn" onClick={() => handleFefoSplit(idx)}>
                          Exceeds batch ({row.available_qty}) · Split FEFO
                        </button>
                      </div>
                    )}
                  </td>
                  <td>{row.o_mrp.toFixed(2)}</td>
                  <td>{row.hsn}</td>
                  <td>{row.batch_no}</td>
                  <td>{row.exp_date}</td>
                  <td>
                    <input
                      type="number"
                      min="1"
                      value={row.qty}
                      disabled={Boolean(savedBill)}
                      onChange={(e) => updateRow(idx, "qty", e.target.value)}
                      className="cell-input"
                    />
                  </td>
                  <td>
                    <input
                      type="number"
                      min="0"
                      value={row.free_qty}
                      disabled={Boolean(savedBill)}
                      onChange={(e) => updateRow(idx, "free_qty", e.target.value)}
                      className="cell-input"
                    />
                  </td>
                  <td>{row.mrp.toFixed(2)}</td>
                  <td>
                    <input
                      type="number"
                      step="0.01"
                      min="0"
                      value={row.rate}
                      disabled={Boolean(savedBill)}
                      onChange={(e) => updateRow(idx, "rate", e.target.value)}
                      className="cell-input wide"
                    />
                  </td>
                  <td>
                    <input
                      type="number"
                      step="0.01"
                      min="0"
                      max="100"
                      value={row.dis_percent}
                      disabled={Boolean(savedBill)}
                      onChange={(e) => updateRow(idx, "dis_percent", e.target.value)}
                      className="cell-input"
                    />
                  </td>
                  {isIgst ? (
                    <td>
                      <input
                        type="number"
                        step="0.01"
                        min="0"
                        max="100"
                        value={row.igst_percent}
                        disabled={Boolean(savedBill)}
                        onChange={(e) => updateRow(idx, "igst_percent", e.target.value)}
                        className="cell-input"
                      />
                    </td>
                  ) : (
                    <>
                      <td>
                        <input
                          type="number"
                          step="0.01"
                          min="0"
                          max="100"
                          value={row.sgst_percent}
                          disabled={Boolean(savedBill)}
                          onChange={(e) => updateRow(idx, "sgst_percent", e.target.value)}
                          className="cell-input"
                        />
                      </td>
                      <td>
                        <input
                          type="number"
                          step="0.01"
                          min="0"
                          max="100"
                          value={row.cgst_percent}
                          disabled={Boolean(savedBill)}
                          onChange={(e) => updateRow(idx, "cgst_percent", e.target.value)}
                          className="cell-input"
                        />
                      </td>
                    </>
                  )}
                  <td className="text-right">{row.amount.toFixed(2)}</td>
                  <td className="no-print">
                    {!savedBill && (
                      <button type="button" className="btn-remove" onClick={() => removeRow(idx)}>
                        ×
                      </button>
                    )}
                  </td>
                </tr>
              ))
            )}
          </tbody>
        </table>

        {/* Footer: GST Slab Breakdown (Left) + Totals Box (Right) */}
        <div className="invoice-footer-grid">
          <table className="gst-summary-table">
            <thead>
              <tr>
                <th>CLASS</th>
                <th>TOTAL</th>
                <th>SCH.</th>
                <th>DISC.</th>
                {isIgst ? <th>IGST</th> : <><th>SGST</th><th>CGST</th></>}
                <th>TOTAL GST</th>
              </tr>
            </thead>
            <tbody>
              {Object.entries(calculations.slabMap).map(([label, s]) => (
                <tr key={label}>
                  <td className="text-left">{label}</td>
                  <td>{s.taxable.toFixed(2)}</td>
                  <td>{s.sch.toFixed(2)}</td>
                  <td>{s.disc.toFixed(2)}</td>
                  {isIgst ? <td>{(s.igst || 0).toFixed(2)}</td> : <><td>{s.sgst.toFixed(2)}</td><td>{s.cgst.toFixed(2)}</td></>}
                  <td>{(s.sgst + s.cgst + (s.igst || 0)).toFixed(2)}</td>
                </tr>
              ))}
              <tr className="gst-total-row">
                <td className="text-left">TOTAL</td>
                <td>{calculations.subtotal.toFixed(2)}</td>
                <td>0.00</td>
                <td>{calculations.totalDiscount.toFixed(2)}</td>
                {isIgst ? <td>{calculations.igstPayable.toFixed(2)}</td> : <><td>{calculations.sgstPayable.toFixed(2)}</td><td>{calculations.cgstPayable.toFixed(2)}</td></>}
                <td>{(calculations.sgstPayable + calculations.cgstPayable + calculations.igstPayable).toFixed(2)}</td>
              </tr>
            </tbody>
          </table>

          <div className="totals-box">
            <div className="total-line">
              <span>SUB TOTAL</span>
              <span>{calculations.subtotal.toFixed(2)}</span>
            </div>
            <div className="total-line">
              <span>TOTAL DISCOUNT</span>
              <span>{calculations.totalDiscount.toFixed(2)}</span>
            </div>
            {isIgst ? (
              <div className="total-line">
                <span>IGST PAYABLE</span>
                <span>{calculations.igstPayable.toFixed(2)}</span>
              </div>
            ) : (
              <>
                <div className="total-line">
                  <span>SGST PAYABLE</span>
                  <span>{calculations.sgstPayable.toFixed(2)}</span>
                </div>
                <div className="total-line">
                  <span>CGST PAYABLE</span>
                  <span>{calculations.cgstPayable.toFixed(2)}</span>
                </div>
              </>
            )}
            <div className="total-line">
              <span>CR/DR NOTE</span>
              <input
                type="number"
                step="0.01"
                value={crDrNote}
                disabled={Boolean(savedBill)}
                onChange={(e) => setCrDrNote(e.target.value)}
                className="cell-input wide"
              />
            </div>
            <div className="total-line">
              <span>
                ROUND OFF{" "}
                {!savedBill && (
                  <button type="button" className="round-btn no-print" onClick={handleAutoRoundOff}>
                    Auto
                  </button>
                )}
              </span>
              <input
                type="number"
                step="0.01"
                min="-10"
                max="10"
                value={roundOff}
                disabled={Boolean(savedBill)}
                onChange={(e) => setRoundOff(e.target.value)}
                className="cell-input wide"
              />
            </div>
            <div className="total-line grand-total">
              <span>GRAND TOTAL</span>
              <span>{calculations.grandTotal.toFixed(2)}</span>
            </div>
            {calculations.totalRefunded > 0 && (
              <>
                <div className="total-line return-credit-line">
                  <span>CREDIT NOTE / RETURNED</span>
                  <span>-{calculations.totalRefunded.toFixed(2)}</span>
                </div>
                <div className="total-line grand-total">
                  <span>NET PAYABLE</span>
                  <span>{calculations.netAfterReturns.toFixed(2)}</span>
                </div>
              </>
            )}
          </div>
        </div>

        <div className="amount-words-bar">
          <strong>Rs. {numberToIndianWords(calculations.totalRefunded > 0 ? calculations.netAfterReturns : calculations.grandTotal)} only</strong>
        </div>

        <div className="invoice-bottom-bar">
          <div className="terms-box">
            <strong>Terms &amp; Conditions</strong>
            {(storeDefaults.default_terms || DEFAULT_TERMS).split("\n").filter(Boolean).map((line, i) => (
              <p key={i}>{line}</p>
            ))}
          </div>
          <div className="signature-box">
            <p>
              <strong>For {seller.seller_name}</strong>
            </p>
            <div className="sig-space" />
            <p>Authorised Signatory</p>
          </div>
        </div>
      </div>
    </div>
  );
}
