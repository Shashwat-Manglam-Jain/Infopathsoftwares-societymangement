# fmt: off
DEFAULT_CHART_OF_ACCOUNTS = [
    # =========================================================================
    # ASSETS (Sxxx) — Balance Sheet
    # =========================================================================
    {
        'code': 'S001', 'name': 'Assets', 'group': 'asset', 'type': 'other',
        'parent': None, 'related': 'group', 'report': 'balance_sheet',
        'allow_txn': False, 'order': 100,
    },
    {
        'code': 'S001A', 'name': 'Cash & Bank Balances', 'group': 'asset', 'type': 'other',
        'parent': 'S001', 'related': 'group', 'report': 'balance_sheet',
        'allow_txn': False, 'order': 100,
    },
    {
        'code': 'S002', 'name': 'Cash in Hand', 'group': 'asset', 'type': 'cash',
        'parent': 'S001A', 'related': 'general', 'report': 'balance_sheet',
        'per_branch': True, 'order': 101,
    },
    {
        'code': 'S003', 'name': 'Bank Accounts', 'group': 'asset', 'type': 'bank',
        'parent': 'S001A', 'related': 'group', 'report': 'balance_sheet',
        'allow_txn': False, 'order': 102,
    },
    {
        'code': 'S010', 'name': 'Loans & Advances (Members)', 'group': 'asset', 'type': 'loans_given',
        'parent': 'S001', 'related': 'group', 'report': 'balance_sheet',
        'allow_txn': False, 'order': 103,
    },
    {
        'code': 'S004', 'name': 'Fixed Assets', 'group': 'asset', 'type': 'other',
        'parent': 'S001', 'related': 'group', 'report': 'balance_sheet',
        'allow_txn': False, 'order': 140,
    },
    {
        'code': 'S004A', 'name': 'Building', 'group': 'asset', 'type': 'other',
        'parent': 'S004', 'related': 'general', 'report': 'balance_sheet', 'order': 141,
    },
    {
        'code': 'S004B', 'name': 'Furniture & Dead Stock', 'group': 'asset', 'type': 'other',
        'parent': 'S004', 'related': 'general', 'report': 'balance_sheet', 'order': 142,
    },
    {
        'code': 'S004C', 'name': 'Computer Hardware', 'group': 'asset', 'type': 'other',
        'parent': 'S004', 'related': 'general', 'report': 'balance_sheet', 'order': 143,
    },
    {
        'code': 'S004D', 'name': 'Printer', 'group': 'asset', 'type': 'other',
        'parent': 'S004', 'related': 'general', 'report': 'balance_sheet', 'order': 144,
    },
    {
        'code': 'S004E', 'name': 'CCTV Camera', 'group': 'asset', 'type': 'other',
        'parent': 'S004', 'related': 'general', 'report': 'balance_sheet', 'order': 145,
    },
    {
        'code': 'S004F', 'name': 'Cash Counting Machine', 'group': 'asset', 'type': 'other',
        'parent': 'S004', 'related': 'general', 'report': 'balance_sheet', 'order': 146,
    },
    {
        'code': 'S006', 'name': 'Other Receivables', 'group': 'asset', 'type': 'other',
        'parent': 'S001', 'related': 'group', 'report': 'balance_sheet',
        'allow_txn': False, 'order': 160,
    },
    {
        'code': 'S005', 'name': 'Interest Accrued on Loans', 'group': 'asset', 'type': 'other',
        'parent': 'S006', 'related': 'interest_receivable', 'report': 'balance_sheet', 'order': 150,
    },
    {
        'code': 'S006A', 'name': 'Advance Deposit (House Owner)', 'group': 'asset', 'type': 'other',
        'parent': 'S006', 'related': 'advance', 'report': 'balance_sheet', 'order': 161,
    },
    {
        'code': 'S006B', 'name': 'Advance Deposit (Telephone)', 'group': 'asset', 'type': 'other',
        'parent': 'S006', 'related': 'advance', 'report': 'balance_sheet', 'order': 162,
    },
    {
        'code': 'S006C', 'name': 'Software Advance', 'group': 'asset', 'type': 'other',
        'parent': 'S006', 'related': 'advance', 'report': 'balance_sheet', 'order': 163,
    },
    {
        'code': 'S006D', 'name': 'Audit Fee Advance', 'group': 'asset', 'type': 'other',
        'parent': 'S006', 'related': 'advance', 'report': 'balance_sheet', 'order': 164,
    },
    {
        'code': 'S007', 'name': 'Employee Advance', 'group': 'asset', 'type': 'other',
        'parent': 'S006', 'related': 'advance', 'report': 'balance_sheet', 'order': 165,
    },
    {
        'code': 'S007A', 'name': 'Court Case Expenses Advance', 'group': 'asset', 'type': 'other',
        'parent': 'S006', 'related': 'advance', 'report': 'balance_sheet', 'order': 166,
    },
    {
        'code': 'S007B', 'name': 'Legal Expenses Advance', 'group': 'asset', 'type': 'other',
        'parent': 'S006', 'related': 'advance', 'report': 'balance_sheet', 'order': 167,
    },
    {
        'code': 'S007C', 'name': 'RRC Expenses Advance', 'group': 'asset', 'type': 'other',
        'parent': 'S006', 'related': 'advance', 'report': 'balance_sheet', 'order': 168,
    },
    {
        'code': 'S007D', 'name': 'Insurance Advance', 'group': 'asset', 'type': 'other',
        'parent': 'S006', 'related': 'advance', 'report': 'balance_sheet', 'order': 169,
    },
    {
        'code': 'S007E', 'name': 'Data Entry Advance', 'group': 'asset', 'type': 'other',
        'parent': 'S006', 'related': 'advance', 'report': 'balance_sheet', 'order': 170,
    },
    {
        'code': 'S007F', 'name': 'Notice Fee Advance', 'group': 'asset', 'type': 'other',
        'parent': 'S006', 'related': 'advance', 'report': 'balance_sheet', 'order': 171,
    },
    {
        'code': 'S007G', 'name': 'ADR Office Advance', 'group': 'asset', 'type': 'other',
        'parent': 'S006', 'related': 'advance', 'report': 'balance_sheet', 'order': 172,
    },
    {
        'code': 'S008', 'name': 'TDS Receivable', 'group': 'asset', 'type': 'other',
        'parent': 'S006', 'related': 'general', 'report': 'balance_sheet', 'order': 175,
    },
    {
        'code': 'S009', 'name': 'Investments', 'group': 'asset', 'type': 'bank',
        'parent': 'S001', 'related': 'group', 'report': 'balance_sheet',
        'allow_txn': False, 'order': 130,
    },
    {
        'code': 'S009A', 'name': 'FD/RD Investment Accounts', 'group': 'asset', 'type': 'other',
        'parent': 'S009', 'related': 'group', 'report': 'balance_sheet',
        'allow_txn': False, 'order': 131,
    },
    {
        'code': 'S060', 'name': 'Interest Receivable on Bank FD', 'group': 'asset', 'type': 'other',
        'parent': 'S006', 'related': 'interest_receivable', 'report': 'balance_sheet', 'order': 135,
    },
    {
        'code': 'S060A', 'name': 'Bank FD TDS Receivable', 'group': 'asset', 'type': 'other',
        'parent': 'S006', 'related': 'general', 'report': 'balance_sheet', 'order': 136,
    },
    {
        'code': 'S011', 'name': 'Other Assets', 'group': 'asset', 'type': 'other',
        'parent': 'S001', 'related': 'other', 'report': 'balance_sheet', 'order': 180,
    },
    {
        'code': 'S011A', 'name': 'Society Fixed Asset (Property)', 'group': 'asset', 'type': 'other',
        'parent': 'S011', 'related': 'general', 'report': 'balance_sheet', 'order': 181,
    },
    {
        'code': 'S011B', 'name': 'Share Purchase (Other Cooperatives)', 'group': 'asset', 'type': 'other',
        'parent': 'S009', 'related': 'group', 'report': 'balance_sheet',
        'allow_txn': False, 'order': 182,
    },
    {
        'code': 'S011C', 'name': 'Reserve Fund FD Investment', 'group': 'asset', 'type': 'other',
        'parent': 'S009', 'related': 'general', 'report': 'balance_sheet', 'order': 183,
    },

    # --- Loan sub-heads (ac_codes from legacy head_master) ---
    {
        'code': 'S012', 'name': 'Regular Loan', 'group': 'asset', 'type': 'loans_given',
        'parent': 'S010', 'related': 'loan', 'report': 'balance_sheet',
        'interest_affected': True, 'overdue_affected': True, 'int_code': 'I003', 'ac_code': '026', 'order': 110,
    },
    {
        'code': 'S013', 'name': 'Emergency Loan', 'group': 'asset', 'type': 'loans_given',
        'parent': 'S010', 'related': 'loan', 'report': 'balance_sheet',
        'interest_affected': True, 'overdue_affected': True, 'int_code': 'I003', 'ac_code': '027', 'order': 111,
    },
    {
        'code': 'S014', 'name': 'Loan Against FD', 'group': 'asset', 'type': 'loans_given',
        'parent': 'S010', 'related': 'loan', 'report': 'balance_sheet',
        'interest_affected': True, 'overdue_affected': True, 'int_code': 'I003', 'ac_code': '028', 'order': 112,
    },
    {
        'code': 'S015', 'name': 'Loan Against Pigmmy', 'group': 'asset', 'type': 'loans_given',
        'parent': 'S010', 'related': 'loan', 'report': 'balance_sheet',
        'interest_affected': True, 'overdue_affected': True, 'int_code': 'I003', 'ac_code': '029', 'order': 113,
    },
    {
        'code': 'S016', 'name': 'Gold Loan', 'group': 'asset', 'type': 'loans_given',
        'parent': 'S010', 'related': 'loan', 'report': 'balance_sheet',
        'interest_affected': True, 'overdue_affected': True, 'int_code': 'I003', 'ac_code': '092', 'order': 114,
    },
    {
        'code': 'S017', 'name': 'Property Mortgage Loan', 'group': 'asset', 'type': 'loans_given',
        'parent': 'S010', 'related': 'loan', 'report': 'balance_sheet',
        'interest_affected': True, 'overdue_affected': True, 'int_code': 'I003', 'ac_code': '063', 'order': 115,
    },
    {
        'code': 'S018', 'name': 'Loan Against RD', 'group': 'asset', 'type': 'loans_given',
        'parent': 'S010', 'related': 'loan', 'report': 'balance_sheet',
        'interest_affected': True, 'overdue_affected': True, 'int_code': 'I003', 'ac_code': '033', 'order': 116,
    },

    # =========================================================================
    # LIABILITIES (Lxxx) — Balance Sheet
    # =========================================================================
    {
        'code': 'L001', 'name': 'Liabilities', 'group': 'liability', 'type': 'other',
        'parent': None, 'related': 'group', 'report': 'balance_sheet',
        'allow_txn': False, 'order': 200,
    },
    {
        'code': 'L013', 'name': 'Deposits', 'group': 'liability', 'type': 'other',
        'parent': 'L001', 'related': 'group', 'report': 'balance_sheet',
        'allow_txn': False, 'order': 209,
    },
    {
        'code': 'L014', 'name': 'Savings Deposits', 'group': 'liability', 'type': 'deposits_taken',
        'parent': 'L013', 'related': 'saving', 'report': 'balance_sheet',
        'interest_given': True, 'int_code': 'E006', 'ac_code': '006', 'order': 210,
    },
    {
        'code': 'L016', 'name': 'Fixed Deposits', 'group': 'liability', 'type': 'deposits_taken',
        'parent': 'L013', 'related': 'fixed', 'report': 'balance_sheet',
        'interest_given': True, 'int_code': 'E002', 'ac_code': '008', 'order': 211,
    },
    {
        'code': 'L019', 'name': 'Recurring Deposits', 'group': 'liability', 'type': 'deposits_taken',
        'parent': 'L013', 'related': 'recurring', 'report': 'balance_sheet',
        'interest_given': True, 'int_code': 'E003', 'ac_code': '011', 'order': 212,
    },
    {
        'code': 'L020', 'name': 'Current Accounts', 'group': 'liability', 'type': 'deposits_taken',
        'parent': 'L013', 'related': 'current', 'report': 'balance_sheet', 'ac_code': '002', 'order': 213,
    },
    {
        'code': 'L015', 'name': 'Daily / Pigmmy Deposits', 'group': 'liability', 'type': 'deposits_taken',
        'parent': 'L013', 'related': 'client', 'report': 'balance_sheet',
        'interest_given': True, 'int_code': 'E004', 'ac_code': '007', 'order': 214,
    },
    {
        'code': 'L017', 'name': 'Monthly Recurring (Pigmmy)', 'group': 'liability', 'type': 'deposits_taken',
        'parent': 'L013', 'related': 'client', 'report': 'balance_sheet',
        'interest_given': True, 'int_code': 'E003', 'ac_code': '034', 'order': 215,
    },
    {
        'code': 'L018', 'name': 'Security Deposits', 'group': 'liability', 'type': 'deposits_taken',
        'parent': 'L013', 'related': 'security', 'report': 'balance_sheet', 'ac_code': '003', 'order': 216,
    },
    {
        'code': 'L049', 'name': 'Agent Security Deposit', 'group': 'liability', 'type': 'deposits_taken',
        'parent': 'L013', 'related': 'security', 'report': 'balance_sheet', 'ac_code': '074', 'order': 217,
    },
    {
        'code': 'L021', 'name': 'Other Liabilities & Provisions', 'group': 'liability', 'type': 'other',
        'parent': 'L001', 'related': 'group', 'report': 'balance_sheet',
        'allow_txn': False, 'order': 228,
    },
    {
        'code': 'L008', 'name': 'Interest Payable on Deposits', 'group': 'liability', 'type': 'other',
        'parent': 'L021', 'related': 'interest_payable', 'report': 'balance_sheet', 'order': 230,
    },
    {
        'code': 'L008A', 'name': 'FD Interest Payable', 'group': 'liability', 'type': 'other',
        'parent': 'L021', 'related': 'interest_payable', 'report': 'balance_sheet', 'order': 231,
    },
    {
        'code': 'L009', 'name': 'TDS Payable', 'group': 'liability', 'type': 'other',
        'parent': 'L021', 'related': 'general', 'report': 'balance_sheet', 'order': 232,
    },
    {
        'code': 'L009A', 'name': 'Agent TDS Payable', 'group': 'liability', 'type': 'other',
        'parent': 'L021', 'related': 'general', 'report': 'balance_sheet', 'order': 233,
    },
    {
        'code': 'L010', 'name': 'Sundry Creditors', 'group': 'liability', 'type': 'other',
        'parent': 'L021', 'related': 'general', 'report': 'balance_sheet', 'order': 234,
    },
    {
        'code': 'L011', 'name': 'Other Payable Provisions', 'group': 'liability', 'type': 'other',
        'parent': 'L021', 'related': 'group', 'report': 'balance_sheet',
        'allow_txn': False, 'order': 235,
    },
    {
        'code': 'L011A', 'name': 'Training Fund Payable', 'group': 'liability', 'type': 'other',
        'parent': 'L011', 'related': 'general', 'report': 'balance_sheet', 'order': 236,
    },
    {
        'code': 'L011B', 'name': 'Audit Fees Payable', 'group': 'liability', 'type': 'other',
        'parent': 'L011', 'related': 'general', 'report': 'balance_sheet', 'order': 237,
    },
    {
        'code': 'L011C', 'name': 'Advertisement Fund Payable', 'group': 'liability', 'type': 'other',
        'parent': 'L011', 'related': 'general', 'report': 'balance_sheet', 'order': 238,
    },
    {
        'code': 'L011D', 'name': 'Employee Bonus Payable', 'group': 'liability', 'type': 'other',
        'parent': 'L011', 'related': 'general', 'report': 'balance_sheet', 'order': 239,
    },
    {
        'code': 'L011E', 'name': 'Agent Development Fund', 'group': 'liability', 'type': 'other',
        'parent': 'L011', 'related': 'general', 'report': 'balance_sheet', 'order': 240,
    },
    {
        'code': 'L011F', 'name': 'Co-operative Society Contribution', 'group': 'liability', 'type': 'other',
        'parent': 'L011', 'related': 'general', 'report': 'balance_sheet', 'order': 241,
    },
    {
        'code': 'L011G', 'name': 'Loan Recovery Pathak Nidhi', 'group': 'liability', 'type': 'other',
        'parent': 'L011', 'related': 'general', 'report': 'balance_sheet', 'order': 242,
    },
    {
        'code': 'L011H', 'name': 'NPA Provision', 'group': 'liability', 'type': 'other',
        'parent': 'L011', 'related': 'general', 'report': 'balance_sheet', 'order': 243,
    },
    {
        'code': 'L011I', 'name': 'Building Fund Provision', 'group': 'liability', 'type': 'other',
        'parent': 'L011', 'related': 'general', 'report': 'balance_sheet', 'order': 244,
    },
    {
        'code': 'L050', 'name': 'Director Security Deposit', 'group': 'liability', 'type': 'deposits_taken',
        'parent': 'L013', 'related': 'fixed', 'report': 'balance_sheet', 'ac_code': '075', 'order': 218,
    },
    {
        'code': 'L011J', 'name': 'Election Fund Provision', 'group': 'liability', 'type': 'other',
        'parent': 'L011', 'related': 'general', 'report': 'balance_sheet', 'order': 245,
    },
    {
        'code': 'L011K', 'name': 'Member Welfare Fund Provision', 'group': 'liability', 'type': 'other',
        'parent': 'L011', 'related': 'general', 'report': 'balance_sheet', 'order': 246,
    },
    {
        'code': 'L011L', 'name': 'Salary Payable', 'group': 'liability', 'type': 'other',
        'parent': 'L011', 'related': 'general', 'report': 'balance_sheet', 'order': 247,
    },
    {
        'code': 'L052', 'name': 'Uttam Jindagi (Insurance Deposit)', 'group': 'liability', 'type': 'other',
        'parent': 'L021', 'related': 'general', 'report': 'balance_sheet', 'order': 248,
    },
    {
        'code': 'L053', 'name': 'Fixed Asset Sale Advance', 'group': 'liability', 'type': 'other',
        'parent': 'L021', 'related': 'general', 'report': 'balance_sheet', 'order': 249,
    },
    {
        'code': 'L051', 'name': 'Bank Overdraft', 'group': 'liability', 'type': 'other',
        'parent': 'L021', 'related': 'group', 'report': 'balance_sheet',
        'allow_txn': False, 'order': 250,
    },

    # =========================================================================
    # CAPITAL & RESERVES (L5xx) — Balance Sheet (Liabilities side)
    # =========================================================================
    {
        'code': 'L500', 'name': 'Capital & Reserves', 'group': 'liability', 'type': 'other',
        'parent': 'L001', 'related': 'group', 'report': 'balance_sheet',
        'allow_txn': False, 'order': 260,
    },
    {
        'code': 'L501', 'name': 'Share Capital', 'group': 'liability', 'type': 'share_capital',
        'parent': 'L500', 'related': 'share_capital', 'report': 'balance_sheet', 'ac_code': '003', 'order': 261,
    },
    {
        'code': 'L501A', 'name': 'Nominal Share Holder', 'group': 'liability', 'type': 'share_capital',
        'parent': 'L500', 'related': 'share_capital', 'report': 'balance_sheet', 'ac_code': '094', 'order': 262,
    },
    {
        'code': 'L502', 'name': 'Statutory Reserve Fund (25%)', 'group': 'liability', 'type': 'reserve_fund',
        'parent': 'L500', 'related': 'general', 'report': 'balance_sheet', 'order': 263,
    },
    {
        'code': 'L503', 'name': 'Building Fund', 'group': 'liability', 'type': 'other',
        'parent': 'L500', 'related': 'general', 'report': 'balance_sheet', 'order': 264,
    },
    {
        'code': 'L504', 'name': 'Education Fund', 'group': 'liability', 'type': 'other',
        'parent': 'L500', 'related': 'general', 'report': 'balance_sheet', 'order': 265,
    },
    {
        'code': 'L505', 'name': 'Depreciation Fund', 'group': 'liability', 'type': 'other',
        'parent': 'L500', 'related': 'general', 'report': 'balance_sheet', 'order': 266,
    },
    {
        'code': 'L506', 'name': 'Profit & Loss Account', 'group': 'liability', 'type': 'other',
        'parent': 'L500', 'related': 'general', 'report': 'balance_sheet', 'order': 270,
    },
    {
        'code': 'L506A', 'name': 'Accumulated Profit', 'group': 'liability', 'type': 'other',
        'parent': 'L506', 'related': 'general', 'report': 'balance_sheet', 'order': 271,
    },
    {
        'code': 'L507', 'name': 'Social Welfare Fund', 'group': 'liability', 'type': 'other',
        'parent': 'L500', 'related': 'general', 'report': 'balance_sheet', 'order': 272,
    },
    {
        'code': 'L508', 'name': 'Member Welfare Fund', 'group': 'liability', 'type': 'other',
        'parent': 'L500', 'related': 'general', 'report': 'balance_sheet', 'order': 273,
    },
    {
        'code': 'L509', 'name': 'Election Fund', 'group': 'liability', 'type': 'other',
        'parent': 'L500', 'related': 'general', 'report': 'balance_sheet', 'order': 274,
    },
    {
        'code': 'L510', 'name': 'Investment Up/Down Fund', 'group': 'liability', 'type': 'other',
        'parent': 'L500', 'related': 'general', 'report': 'balance_sheet', 'order': 275,
    },
    {
        'code': 'L511', 'name': 'Dividend', 'group': 'liability', 'type': 'other',
        'parent': 'L500', 'related': 'shares', 'report': 'balance_sheet', 'ac_code': '056', 'order': 276,
    },
    {
        'code': 'L512', 'name': 'NPA Profit & Loss Reserve', 'group': 'liability', 'type': 'other',
        'parent': 'L500', 'related': 'general', 'report': 'balance_sheet', 'order': 277,
    },

    # =========================================================================
    # INCOME (Ixxx) — Profit & Loss
    # =========================================================================
    {
        'code': 'I001', 'name': 'Income', 'group': 'income', 'type': 'other',
        'parent': None, 'related': 'group', 'report': 'profit_loss',
        'allow_txn': False, 'order': 300,
    },
    {
        'code': 'I003', 'name': 'Interest Received on Loans', 'group': 'income', 'type': 'interest_income',
        'parent': 'I001', 'related': 'interest_received', 'report': 'profit_loss', 'order': 301,
    },
    {
        'code': 'I002', 'name': 'Processing Fees / Loan Form Fees', 'group': 'income', 'type': 'other',
        'parent': 'I001', 'related': 'general', 'report': 'profit_loss', 'order': 302,
    },
    {
        'code': 'I006', 'name': 'Penal Interest Received', 'group': 'income', 'type': 'other',
        'parent': 'I001', 'related': 'interest_received', 'report': 'profit_loss', 'order': 303,
    },
    {
        'code': 'I004', 'name': 'Entry / Membership Fees', 'group': 'income', 'type': 'other',
        'parent': 'I001', 'related': 'general', 'report': 'profit_loss', 'order': 304,
    },
    {
        'code': 'I005', 'name': 'Interest on Bank Investments', 'group': 'income', 'type': 'interest_income',
        'parent': 'I001', 'related': 'interest_received', 'report': 'profit_loss', 'order': 305,
    },
    {
        'code': 'I033', 'name': 'Late Fees', 'group': 'income', 'type': 'other',
        'parent': 'I001', 'related': 'general', 'report': 'profit_loss', 'order': 306,
    },
    {
        'code': 'I007', 'name': 'Locker Rent Received', 'group': 'income', 'type': 'other',
        'parent': 'I001', 'related': 'general', 'report': 'profit_loss', 'order': 307,
    },
    {
        'code': 'I008', 'name': 'Administrative Fees', 'group': 'income', 'type': 'other',
        'parent': 'I001', 'related': 'general', 'report': 'profit_loss', 'order': 308,
    },
    {
        'code': 'I009', 'name': 'Transfer Charges Received', 'group': 'income', 'type': 'other',
        'parent': 'I001', 'related': 'general', 'report': 'profit_loss', 'order': 309,
    },
    {
        'code': 'I010', 'name': 'Agent Commission Received', 'group': 'income', 'type': 'other',
        'parent': 'I001', 'related': 'general', 'report': 'profit_loss', 'order': 310,
    },
    {
        'code': 'I011', 'name': 'Miscellaneous Income', 'group': 'income', 'type': 'other',
        'parent': 'I001', 'related': 'general', 'report': 'profit_loss', 'order': 325,
    },
    {
        'code': 'I012', 'name': 'Daily Collection Commission', 'group': 'income', 'type': 'other',
        'parent': 'I001', 'related': 'general', 'report': 'profit_loss', 'order': 311,
    },
    {
        'code': 'I013', 'name': 'FD Commission Received', 'group': 'income', 'type': 'other',
        'parent': 'I001', 'related': 'general', 'report': 'profit_loss', 'order': 312,
    },
    {
        'code': 'I014', 'name': 'RD Commission Received', 'group': 'income', 'type': 'other',
        'parent': 'I001', 'related': 'general', 'report': 'profit_loss', 'order': 313,
    },
    {
        'code': 'I015', 'name': 'Share Transfer Fees', 'group': 'income', 'type': 'other',
        'parent': 'I001', 'related': 'general', 'report': 'profit_loss', 'order': 314,
    },
    {
        'code': 'I016', 'name': 'Passbook Fees Received', 'group': 'income', 'type': 'other',
        'parent': 'I001', 'related': 'general', 'report': 'profit_loss', 'order': 315,
    },
    {
        'code': 'I017', 'name': 'Notice Fee Received', 'group': 'income', 'type': 'other',
        'parent': 'I001', 'related': 'general', 'report': 'profit_loss', 'order': 316,
    },
    {
        'code': 'I018', 'name': 'Insurance Fees Received', 'group': 'income', 'type': 'other',
        'parent': 'I001', 'related': 'general', 'report': 'profit_loss', 'order': 317,
    },
    {
        'code': 'I019', 'name': 'Court Case Charges Received', 'group': 'income', 'type': 'other',
        'parent': 'I001', 'related': 'general', 'report': 'profit_loss', 'order': 318,
    },
    {
        'code': 'I020', 'name': 'Bank Interest Received', 'group': 'income', 'type': 'interest_income',
        'parent': 'I001', 'related': 'group', 'report': 'profit_loss',
        'allow_txn': False, 'order': 319,
    },
    {
        'code': 'I021', 'name': 'TDS Received', 'group': 'income', 'type': 'other',
        'parent': 'I001', 'related': 'general', 'report': 'profit_loss', 'order': 320,
    },
    {
        'code': 'I022', 'name': 'FD Interest Recovered', 'group': 'income', 'type': 'other',
        'parent': 'I001', 'related': 'interest_received', 'report': 'profit_loss', 'order': 321,
    },
    {
        'code': 'I023', 'name': 'Loan Recovery Charges Received', 'group': 'income', 'type': 'other',
        'parent': 'I001', 'related': 'general', 'report': 'profit_loss', 'order': 322,
    },
    {
        'code': 'I024', 'name': 'Bank Charges Received', 'group': 'income', 'type': 'other',
        'parent': 'I001', 'related': 'general', 'report': 'profit_loss', 'order': 323,
    },
    {
        'code': 'I025', 'name': 'Cheque Return Charges Received', 'group': 'income', 'type': 'other',
        'parent': 'I001', 'related': 'general', 'report': 'profit_loss', 'order': 324,
    },
    {
        'code': 'I026', 'name': 'FD Investment Interest Received', 'group': 'income', 'type': 'interest_income',
        'parent': 'I001', 'related': 'interest_received', 'report': 'profit_loss', 'order': 326,
    },
    {
        'code': 'I027', 'name': 'Fixed Asset Sale Profit', 'group': 'income', 'type': 'other',
        'parent': 'I001', 'related': 'general', 'report': 'profit_loss', 'order': 327,
    },
    {
        'code': 'I028', 'name': 'Incidental Charges Received', 'group': 'income', 'type': 'other',
        'parent': 'I001', 'related': 'general', 'report': 'profit_loss', 'order': 328,
    },
    {
        'code': 'I029', 'name': 'Service Tax / GST Received', 'group': 'income', 'type': 'other',
        'parent': 'I001', 'related': 'general', 'report': 'profit_loss', 'order': 329,
    },
    {
        'code': 'I030', 'name': 'Penalty Received', 'group': 'income', 'type': 'other',
        'parent': 'I001', 'related': 'general', 'report': 'profit_loss', 'order': 330,
    },
    {
        'code': 'I031', 'name': 'Saanugrah Anudan Received', 'group': 'income', 'type': 'other',
        'parent': 'I001', 'related': 'general', 'report': 'profit_loss', 'order': 331,
    },
    {
        'code': 'I032', 'name': 'Dividend Received', 'group': 'income', 'type': 'other',
        'parent': 'I001', 'related': 'general', 'report': 'profit_loss', 'order': 332,
    },

    # =========================================================================
    # EXPENSES (Exxx) — Profit & Loss
    # =========================================================================
    {
        'code': 'E001', 'name': 'Expenses', 'group': 'expense', 'type': 'other',
        'parent': None, 'related': 'group', 'report': 'profit_loss',
        'allow_txn': False, 'order': 400,
    },

    # --- Interest Expenses ---
    {
        'code': 'E006', 'name': 'Interest Paid on Savings Deposits', 'group': 'expense', 'type': 'interest_expense',
        'parent': 'E001', 'related': 'interest_paid', 'report': 'profit_loss', 'order': 401,
    },
    {
        'code': 'E002', 'name': 'Interest Paid on Fixed Deposits', 'group': 'expense', 'type': 'interest_expense',
        'parent': 'E001', 'related': 'interest_paid', 'report': 'profit_loss', 'order': 402,
    },
    {
        'code': 'E003', 'name': 'Interest Paid on Recurring Deposits', 'group': 'expense', 'type': 'interest_expense',
        'parent': 'E001', 'related': 'interest_paid', 'report': 'profit_loss', 'order': 403,
    },
    {
        'code': 'E004', 'name': 'Interest Paid on Daily / Pigmmy', 'group': 'expense', 'type': 'interest_expense',
        'parent': 'E001', 'related': 'interest_paid', 'report': 'profit_loss', 'order': 404,
    },
    {
        'code': 'E005', 'name': 'Interest Paid on Security Deposits', 'group': 'expense', 'type': 'interest_expense',
        'parent': 'E001', 'related': 'interest_paid', 'report': 'profit_loss', 'order': 405,
    },
    {
        'code': 'E007', 'name': 'FD Interest Payable Expense', 'group': 'expense', 'type': 'interest_expense',
        'parent': 'E001', 'related': 'interest_paid', 'report': 'profit_loss', 'order': 406,
    },
    {
        'code': 'E030', 'name': 'Interest on Bank Overdraft', 'group': 'expense', 'type': 'interest_expense',
        'parent': 'E001', 'related': 'interest_paid', 'report': 'profit_loss', 'order': 407,
    },

    # --- Administrative Expenses ---
    {
        'code': 'E010', 'name': 'Salary & Allowances', 'group': 'expense', 'type': 'other',
        'parent': 'E001', 'related': 'general', 'report': 'profit_loss', 'order': 410,
    },
    {
        'code': 'E011', 'name': 'Rent', 'group': 'expense', 'type': 'other',
        'parent': 'E001', 'related': 'general', 'report': 'profit_loss', 'order': 411,
    },
    {
        'code': 'E012', 'name': 'Audit Fees', 'group': 'expense', 'type': 'other',
        'parent': 'E001', 'related': 'general', 'report': 'profit_loss', 'order': 412,
    },
    {
        'code': 'E013', 'name': 'Stationery & Printing', 'group': 'expense', 'type': 'other',
        'parent': 'E001', 'related': 'general', 'report': 'profit_loss', 'order': 413,
    },
    {
        'code': 'E014', 'name': 'Depreciation', 'group': 'expense', 'type': 'other',
        'parent': 'E001', 'related': 'general', 'report': 'profit_loss', 'order': 414,
    },
    {
        'code': 'E015', 'name': 'Postage Expenses', 'group': 'expense', 'type': 'other',
        'parent': 'E001', 'related': 'general', 'report': 'profit_loss', 'order': 415,
    },
    {
        'code': 'E016', 'name': 'Travelling Expenses', 'group': 'expense', 'type': 'other',
        'parent': 'E001', 'related': 'general', 'report': 'profit_loss', 'order': 416,
    },
    {
        'code': 'E017', 'name': 'Legal / Court / Notice Fees', 'group': 'expense', 'type': 'other',
        'parent': 'E001', 'related': 'general', 'report': 'profit_loss', 'order': 417,
    },
    {
        'code': 'E018', 'name': 'Insurance Expenses', 'group': 'expense', 'type': 'other',
        'parent': 'E001', 'related': 'general', 'report': 'profit_loss', 'order': 418,
    },
    {
        'code': 'E019', 'name': 'Daily Agent Commission Paid', 'group': 'expense', 'type': 'other',
        'parent': 'E001', 'related': 'general', 'report': 'profit_loss', 'order': 419,
    },
    {
        'code': 'E019A', 'name': 'RD Agent Commission Paid', 'group': 'expense', 'type': 'other',
        'parent': 'E001', 'related': 'general', 'report': 'profit_loss', 'order': 420,
    },
    {
        'code': 'E019B', 'name': 'FD Commission Paid', 'group': 'expense', 'type': 'other',
        'parent': 'E001', 'related': 'general', 'report': 'profit_loss', 'order': 421,
    },
    {
        'code': 'E020', 'name': 'Dividend on Shares', 'group': 'expense', 'type': 'other',
        'parent': 'E001', 'related': 'general', 'report': 'profit_loss', 'order': 422,
    },
    {
        'code': 'E021', 'name': 'Software Expenses', 'group': 'expense', 'type': 'other',
        'parent': 'E001', 'related': 'general', 'report': 'profit_loss', 'order': 423,
    },
    {
        'code': 'E022', 'name': 'Office Expenses', 'group': 'expense', 'type': 'other',
        'parent': 'E001', 'related': 'general', 'report': 'profit_loss', 'order': 424,
    },
    {
        'code': 'E023', 'name': 'Electricity Expenses', 'group': 'expense', 'type': 'other',
        'parent': 'E001', 'related': 'general', 'report': 'profit_loss', 'order': 425,
    },
    {
        'code': 'E024', 'name': 'Director Meeting Expenses', 'group': 'expense', 'type': 'other',
        'parent': 'E001', 'related': 'general', 'report': 'profit_loss', 'order': 426,
    },
    {
        'code': 'E025', 'name': 'Annual Meeting / Advertisement', 'group': 'expense', 'type': 'other',
        'parent': 'E001', 'related': 'general', 'report': 'profit_loss', 'order': 427,
    },
    {
        'code': 'E026', 'name': 'Training Expenses', 'group': 'expense', 'type': 'other',
        'parent': 'E001', 'related': 'general', 'report': 'profit_loss', 'order': 428,
    },
    {
        'code': 'E027', 'name': 'Nagar Parishad / Municipal Tax', 'group': 'expense', 'type': 'other',
        'parent': 'E001', 'related': 'general', 'report': 'profit_loss', 'order': 429,
    },
    {
        'code': 'E028', 'name': 'Income Tax / Return Filing', 'group': 'expense', 'type': 'other',
        'parent': 'E001', 'related': 'general', 'report': 'profit_loss', 'order': 430,
    },
    {
        'code': 'E029', 'name': 'Loan Recovery Expenses', 'group': 'expense', 'type': 'other',
        'parent': 'E001', 'related': 'general', 'report': 'profit_loss', 'order': 431,
    },
    {
        'code': 'E031', 'name': 'NPA Provision Expense', 'group': 'expense', 'type': 'other',
        'parent': 'E001', 'related': 'general', 'report': 'profit_loss', 'order': 440,
    },
    {
        'code': 'E032', 'name': 'Election Fund Expense', 'group': 'expense', 'type': 'other',
        'parent': 'E001', 'related': 'general', 'report': 'profit_loss', 'order': 441,
    },
    {
        'code': 'E033', 'name': 'Training Fund Expense', 'group': 'expense', 'type': 'other',
        'parent': 'E001', 'related': 'general', 'report': 'profit_loss', 'order': 442,
    },
    {
        'code': 'E034', 'name': 'Building Fund Expense', 'group': 'expense', 'type': 'other',
        'parent': 'E001', 'related': 'general', 'report': 'profit_loss', 'order': 443,
    },
    {
        'code': 'E035', 'name': 'Bank Charges', 'group': 'expense', 'type': 'other',
        'parent': 'E001', 'related': 'general', 'report': 'profit_loss', 'order': 432,
    },
    {
        'code': 'E036', 'name': 'Telephone Expenses', 'group': 'expense', 'type': 'other',
        'parent': 'E001', 'related': 'general', 'report': 'profit_loss', 'order': 433,
    },
    {
        'code': 'E037', 'name': 'Typing & Xerox Expenses', 'group': 'expense', 'type': 'other',
        'parent': 'E001', 'related': 'general', 'report': 'profit_loss', 'order': 434,
    },
    {
        'code': 'E038', 'name': 'Professional Tax', 'group': 'expense', 'type': 'other',
        'parent': 'E001', 'related': 'general', 'report': 'profit_loss', 'order': 435,
    },
    {
        'code': 'E039', 'name': 'Annual Contribution', 'group': 'expense', 'type': 'other',
        'parent': 'E001', 'related': 'general', 'report': 'profit_loss', 'order': 436,
    },
    {
        'code': 'E040', 'name': 'Office Insurance', 'group': 'expense', 'type': 'other',
        'parent': 'E001', 'related': 'general', 'report': 'profit_loss', 'order': 437,
    },
    {
        'code': 'E041', 'name': 'Employee Bonus', 'group': 'expense', 'type': 'other',
        'parent': 'E001', 'related': 'general', 'report': 'profit_loss', 'order': 438,
    },
    {
        'code': 'E042', 'name': 'Data Entry Expenses', 'group': 'expense', 'type': 'other',
        'parent': 'E001', 'related': 'general', 'report': 'profit_loss', 'order': 439,
    },
    {
        'code': 'E043', 'name': 'GST Paid', 'group': 'expense', 'type': 'other',
        'parent': 'E001', 'related': 'general', 'report': 'profit_loss', 'order': 444,
    },
    {
        'code': 'E044', 'name': 'TDS on Bank FD', 'group': 'expense', 'type': 'other',
        'parent': 'E001', 'related': 'general', 'report': 'profit_loss', 'order': 445,
    },
    {
        'code': 'E045', 'name': 'Co-operative Contribution Expense', 'group': 'expense', 'type': 'other',
        'parent': 'E001', 'related': 'general', 'report': 'profit_loss', 'order': 446,
    },
    {
        'code': 'E046', 'name': 'Agent Development Expense', 'group': 'expense', 'type': 'other',
        'parent': 'E001', 'related': 'general', 'report': 'profit_loss', 'order': 447,
    },
    {
        'code': 'E047', 'name': 'Member Welfare Fund Expense', 'group': 'expense', 'type': 'other',
        'parent': 'E001', 'related': 'general', 'report': 'profit_loss', 'order': 448,
    },
    {
        'code': 'E048', 'name': 'Loan Recovery Pathak Nidhi Expense', 'group': 'expense', 'type': 'other',
        'parent': 'E001', 'related': 'general', 'report': 'profit_loss', 'order': 449,
    },
    {
        'code': 'E049', 'name': 'Petrol Charges', 'group': 'expense', 'type': 'other',
        'parent': 'E001', 'related': 'general', 'report': 'profit_loss', 'order': 450,
    },
    {
        'code': 'E050', 'name': 'Saanugrah Anudan', 'group': 'expense', 'type': 'other',
        'parent': 'E001', 'related': 'general', 'report': 'profit_loss', 'order': 451,
    },
    {
        'code': 'E051', 'name': 'Employee Payment / Gratuity', 'group': 'expense', 'type': 'other',
        'parent': 'E001', 'related': 'general', 'report': 'profit_loss', 'order': 452,
    },
    {
        'code': 'E052', 'name': 'Pending Loan Commission', 'group': 'expense', 'type': 'other',
        'parent': 'E001', 'related': 'general', 'report': 'profit_loss', 'order': 453,
    },
    {
        'code': 'E053', 'name': 'Painting / Maintenance', 'group': 'expense', 'type': 'other',
        'parent': 'E001', 'related': 'general', 'report': 'profit_loss', 'order': 454,
    },
    {
        'code': 'E054', 'name': 'TDS Expenses', 'group': 'expense', 'type': 'other',
        'parent': 'E001', 'related': 'general', 'report': 'profit_loss', 'order': 455,
    },
    {
        'code': 'E055', 'name': 'Corporation Tax', 'group': 'expense', 'type': 'other',
        'parent': 'E001', 'related': 'general', 'report': 'profit_loss', 'order': 456,
    },
    {
        'code': 'E056', 'name': 'Notice Expenses', 'group': 'expense', 'type': 'other',
        'parent': 'E001', 'related': 'general', 'report': 'profit_loss', 'order': 457,
    },
    {
        'code': 'E057', 'name': 'Provision for Bad Debts', 'group': 'expense', 'type': 'other',
        'parent': 'E001', 'related': 'general', 'report': 'profit_loss', 'order': 460,
    },
    {
        'code': 'E058', 'name': 'Provision for Standard Assets', 'group': 'expense', 'type': 'other',
        'parent': 'E001', 'related': 'general', 'report': 'profit_loss', 'order': 461,
    },
    {
        'code': 'E059', 'name': 'Provision for Overdue Interest', 'group': 'expense', 'type': 'other',
        'parent': 'E001', 'related': 'general', 'report': 'profit_loss', 'order': 462,
    },
    {
        'code': 'E060', 'name': 'Provision for Contingency', 'group': 'expense', 'type': 'other',
        'parent': 'E001', 'related': 'general', 'report': 'profit_loss', 'order': 463,
    },
    {
        'code': 'E061', 'name': 'Fixed Asset Sale Loss', 'group': 'expense', 'type': 'other',
        'parent': 'E001', 'related': 'general', 'report': 'profit_loss', 'order': 464,
    },
    {
        'code': 'E099', 'name': 'Miscellaneous Expenses', 'group': 'expense', 'type': 'other',
        'parent': 'E001', 'related': 'general', 'report': 'profit_loss', 'order': 499,
    },
]
# fmt: on


def _bulk_setup_coa(branches):
    """Fast path: bulk-insert all COA heads when the table is empty (fresh signup)."""
    from apps.accounting.models import ChartOfAccounts

    code_to_parent_code = {}
    code_to_int_code = {}
    objects = []

    for item in DEFAULT_CHART_OF_ACCOUNTS:
        allow_txn = item.get('allow_txn', True)
        base_attrs = {
            'account_group': item['group'],
            'account_type': item['type'],
            'is_system': True,
            'related_table_name': item.get('related', 'general'),
            'interest_affected': item.get('interest_affected', False),
            'overdue_affected': item.get('overdue_affected', False),
            'interest_given': item.get('interest_given', False),
            'report_position': item.get('report', 'balance_sheet'),
            'display_order': item.get('order', 0),
            'allow_transactions': allow_txn,
            'default_code': True,
            'account_code': item.get('ac_code', ''),
        }

        if item.get('per_branch') and branches:
            for branch in branches:
                code = f'{item["code"]}-{branch.branch_code}'
                obj = ChartOfAccounts(
                    code=code,
                    name=f'{item["name"]} ({branch.branch_name})',
                    branch=branch,
                    **base_attrs,
                )
                objects.append(obj)
                code_to_parent_code[code] = item['parent']
                if item.get('int_code'):
                    code_to_int_code[code] = item['int_code']
        else:
            obj = ChartOfAccounts(code=item['code'], name=item['name'], **base_attrs)
            objects.append(obj)
            code_to_parent_code[item['code']] = item.get('parent')
            if item.get('int_code'):
                code_to_int_code[item['code']] = item['int_code']

    ChartOfAccounts.objects.bulk_create(objects)

    code_to_obj = {obj.code: obj for obj in objects}

    to_update = []
    for obj in objects:
        parent_code = code_to_parent_code.get(obj.code)
        if parent_code and parent_code in code_to_obj:
            obj.parent_id = code_to_obj[parent_code].id
            to_update.append(obj)
    if to_update:
        ChartOfAccounts.objects.bulk_update(to_update, ['parent_id'])

    int_updates = []
    for code, int_code in code_to_int_code.items():
        head = code_to_obj.get(code)
        interest_head = code_to_obj.get(int_code)
        if head and interest_head:
            head.interest_code_id = interest_head.id
            int_updates.append(head)
    if int_updates:
        ChartOfAccounts.objects.bulk_update(int_updates, ['interest_code_id'])

    return {obj.code: obj for obj in objects}


def setup_chart_of_accounts(branches=None, force=False):
    """Create default COA heads. With force=True, updates existing heads to match defaults."""
    from apps.accounting.models import ChartOfAccounts

    if not force and not ChartOfAccounts.objects.exists():
        return _bulk_setup_coa(branches)

    parent_map = {}
    created_objects = {}

    for item in DEFAULT_CHART_OF_ACCOUNTS:
        parent = parent_map.get(item['parent']) if item['parent'] else None
        allow_txn = item.get('allow_txn', True)

        defaults = {
            'name': item['name'],
            'account_group': item['group'],
            'account_type': item['type'],
            'parent': parent,
            'is_system': True,
            'related_table_name': item.get('related', 'general'),
            'interest_affected': item.get('interest_affected', False),
            'overdue_affected': item.get('overdue_affected', False),
            'interest_given': item.get('interest_given', False),
            'report_position': item.get('report', 'balance_sheet'),
            'display_order': item.get('order', 0),
            'allow_transactions': allow_txn,
            'default_code': True,
            'account_code': item.get('ac_code', ''),
        }

        if item.get('per_branch') and branches:
            for branch in branches:
                code = f'{item["code"]}-{branch.branch_code}'
                if force:
                    obj, _ = ChartOfAccounts.objects.update_or_create(
                        code=code,
                        defaults={
                            **defaults,
                            'name': f'{item["name"]} ({branch.branch_name})',
                            'branch': branch,
                        },
                    )
                else:
                    obj, _ = ChartOfAccounts.objects.get_or_create(
                        code=code,
                        defaults={
                            **defaults,
                            'name': f'{item["name"]} ({branch.branch_name})',
                            'branch': branch,
                        },
                    )
                parent_map[code] = obj
                created_objects[code] = obj
        else:
            if force:
                obj, _ = ChartOfAccounts.objects.update_or_create(
                    code=item['code'],
                    defaults=defaults,
                )
            else:
                obj, _ = ChartOfAccounts.objects.get_or_create(
                    code=item['code'],
                    defaults=defaults,
                )
            parent_map[item['code']] = obj
            created_objects[item['code']] = obj

    # Second pass: link interest_code FKs
    for item in DEFAULT_CHART_OF_ACCOUNTS:
        int_code = item.get('int_code')
        if not int_code:
            continue
        head = created_objects.get(item['code'])
        interest_head = created_objects.get(int_code)
        if head and interest_head and head.interest_code_id != interest_head.id:
            head.interest_code = interest_head
            head.save(update_fields=['interest_code'])

    return parent_map
