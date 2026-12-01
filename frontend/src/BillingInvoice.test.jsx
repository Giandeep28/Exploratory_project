import { describe, expect, it, vi, beforeEach } from 'vitest';
import { render, screen, fireEvent, waitFor } from '@testing-library/react';
import '@testing-library/jest-dom/vitest';
import BillingInvoice, { numberToIndianWords } from './components/BillingInvoice';

describe('numberToIndianWords', () => {
  it('formats rupees and paise accurately without rounding away paise', () => {
    expect(numberToIndianWords(92.96)).toBe('Ninety Two and Ninety Six Paise');
    expect(numberToIndianWords(100)).toBe('One Hundred');
    expect(numberToIndianWords(125430.05)).toBe('One Lakh Twenty Five Thousand Four Hundred Thirty and Five Paise');
    expect(numberToIndianWords(0)).toBe('Zero');
  });
});

describe('BillingInvoice POS controls', () => {
  beforeEach(() => {
    globalThis.fetch = vi.fn(async (url) => {
      const target = String(url);
      if (target.includes('/settings')) {
        return {
          ok: true,
          json: async () => ({
            store_name: 'SHREE SHYAM MEDICAL STORE',
            address: 'Bidhauli, Dehradun',
            phone: '8077646448',
            gstin: '05AABCU9603R1ZM',
            dl_numbers: 'UA-DEH-142081',
            pharmacist_name: 'Drx. LAKKI',
            pharmacist_qualification: 'B. PHARMA',
            default_tax_mode: 'exclusive',
            default_terms: 'No returns after 7 days.',
          }),
        };
      }
      if (target.includes('/billing/next-invoice-no')) {
        return { ok: true, json: async () => ({ invoice_no: 'SSM-2026-0001' }) };
      }
      if (target.includes('/billing/inventory')) {
        return {
          ok: true,
          json: async () => ([{
            id: 11,
            medicine_id: 1,
            product_name: 'Crocin Advance',
            brand_name: 'Crocin',
            schedule_type: 'OTC',
            barcode: '8901',
            hsn: '300490',
            batch_no: 'CR-01',
            exp_date: '12/27',
            o_mrp: 30,
            mrp: 30,
            rate: 25,
            sgst_percent: 6,
            cgst_percent: 6,
            quantity: 50,
            low_stock_threshold: 5,
          }]),
        };
      }
      return { ok: true, json: async () => [] };
    });
  });

  it('auto-fills batch sale rate and computes exclusive GST and words', async () => {
    render(<BillingInvoice canVoid={true} />);
    await waitFor(() => expect(screen.getByText(/Crocin Advance \| Batch: CR-01/)).toBeInTheDocument());

    const batchSelect = screen.getByRole('combobox', { name: 'Select medicine and batch' });
    fireEvent.change(batchSelect, { target: { value: '11' } });
    fireEvent.click(screen.getByRole('button', { name: '+ Add Item' }));

    // Auto-filled rate=25, qty=1, 6% SGST + 6% CGST -> 25 + 1.50 + 1.50 = 28.00
    expect(screen.getByText(/Rs\. Twenty Eight only/)).toBeInTheDocument();
    expect(screen.queryByRole('button', { name: /Download PDF/i })).not.toBeInTheDocument();
  });
});
