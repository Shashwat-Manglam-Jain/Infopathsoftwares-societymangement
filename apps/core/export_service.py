from datetime import date, datetime

from openpyxl import Workbook
from openpyxl.styles import Font, PatternFill
from openpyxl.utils import get_column_letter

LANG_INDEX = {'en': 0, 'hi': 1, 'mr': 2}

HEADER_FONT = Font(bold=True, size=11)
HEADER_FILL = PatternFill(start_color='D6EAF8', end_color='D6EAF8', fill_type='solid')

# ---------------------------------------------------------------------------
# Trilingual headers:  (English, Hindi, Marathi)
# ---------------------------------------------------------------------------

HEAD_MASTER_HEADERS = [
    ('code', 'Code', 'कोड', 'कोड'),
    ('name', 'Head Name', 'खाता नाम', 'खाते नाव'),
    ('head_name_regional', 'Regional Name', 'क्षेत्रीय नाम', 'प्रादेशिक नाव'),
    ('account_group', 'Group', 'समूह', 'गट'),
    ('account_type', 'Type', 'प्रकार', 'प्रकार'),
    ('parent__code', 'Parent Code', 'पैरेंट कोड', 'पॅरेंट कोड'),
    ('related_table_name', 'Related Table', 'संबंधित तालिका', 'संबंधित सारणी'),
    ('account_code', 'Account Code', 'खाता कोड', 'खाते कोड'),
    ('opening_balance', 'Opening Balance', 'प्रारंभिक शेष', 'सुरुवातीची शिल्लक'),
    ('credit_balance', 'Credit Balance', 'जमा शेष', 'जमा शिल्लक'),
    ('debit_balance', 'Debit Balance', 'नामे शेष', 'नावे शिल्लक'),
    ('current_balance', 'Current Balance', 'वर्तमान शेष', 'चालू शिल्लक'),
    ('is_active', 'Active', 'सक्रिय', 'सक्रिय'),
    ('display_order', 'Display Order', 'क्रम', 'क्रम'),
]

CUSTOMER_MASTER_HEADERS = [
    ('member_no', 'Member No', 'सदस्य क्र.', 'सदस्य क्र.'),
    ('prefix', 'Prefix', 'उपसर्ग', 'उपसर्ग'),
    ('name', 'Name', 'नाम', 'नाव'),
    ('name_regional', 'Regional Name', 'क्षेत्रीय नाम', 'प्रादेशिक नाव'),
    ('father_name', 'Father Name', 'पिता का नाम', 'वडिलांचे नाव'),
    ('mother_name', 'Mother Name', 'माता का नाम', 'आईचे नाव'),
    ('dob', 'Date of Birth', 'जन्म तिथि', 'जन्म तारीख'),
    ('gender', 'Gender', 'लिंग', 'लिंग'),
    ('marital_status', 'Marital Status', 'वैवाहिक स्थिति', 'वैवाहिक स्थिती'),
    ('aadhar_no', 'Aadhaar No', 'आधार क्र.', 'आधार क्र.'),
    ('pan_no', 'PAN No', 'पैन क्र.', 'पॅन क्र.'),
    ('voter_id', 'Voter ID', 'मतदाता पहचान', 'मतदार ओळखपत्र'),
    ('phone', 'Phone', 'फोन', 'फोन'),
    ('alt_phone', 'Alt Phone', 'वैकल्पिक फोन', 'पर्यायी फोन'),
    ('email', 'Email', 'ईमेल', 'ईमेल'),
    ('address', 'Address', 'पता', 'पत्ता'),
    ('city', 'City', 'शहर', 'शहर'),
    ('state', 'State', 'राज्य', 'राज्य'),
    ('pincode', 'Pincode', 'पिनकोड', 'पिनकोड'),
    ('district', 'District', 'जिला', 'जिल्हा'),
    ('tahsil', 'Tahsil', 'तहसील', 'तालुका'),
    ('occupation', 'Occupation', 'व्यवसाय', 'व्यवसाय'),
    ('monthly_income', 'Monthly Income', 'मासिक आय', 'मासिक उत्पन्न'),
    ('join_date', 'Join Date', 'सदस्यता तिथि', 'सदस्यत्व तारीख'),
    ('exit_date', 'Exit Date', 'निकास तिथि', 'सोडल्याची तारीख'),
    ('status', 'Status', 'स्थिति', 'स्थिती'),
    ('category', 'Category', 'श्रेणी', 'श्रेणी'),
    ('blood_group', 'Blood Group', 'रक्त समूह', 'रक्तगट'),
    ('education', 'Education', 'शिक्षा', 'शिक्षण'),
    ('religion', 'Religion', 'धर्म', 'धर्म'),
    ('caste', 'Caste', 'जाति', 'जात'),
    ('is_director', 'Director', 'निदेशक', 'संचालक'),
    ('is_employee', 'Employee', 'कर्मचारी', 'कर्मचारी'),
    ('is_minor', 'Minor', 'अवयस्क', 'अल्पवयीन'),
    ('is_senior_citizen', 'Senior Citizen', 'वरिष्ठ नागरिक', 'ज्येष्ठ नागरिक'),
    ('guardian_name', 'Guardian Name', 'अभिभावक नाम', 'पालकाचे नाव'),
    ('introducer__member_no', 'Introducer No', 'परिचयकर्ता क्र.', 'ओळखकर्ता क्र.'),
]

ACCOUNT_MASTER_HEADERS = [
    ('account_no', 'Account No', 'खाता क्र.', 'खाते क्र.'),
    ('member__member_no', 'Member No', 'सदस्य क्र.', 'सदस्य क्र.'),
    ('member__name', 'Member Name', 'सदस्य नाम', 'सदस्य नाव'),
    ('gl_head__code', 'GL Code', 'जीएल कोड', 'जीएल कोड'),
    ('gl_head__name', 'GL Head Name', 'जीएल खाता नाम', 'जीएल खाते नाव'),
    ('account_type', 'Account Type', 'खाता प्रकार', 'खाते प्रकार'),
    ('ownership_type', 'Ownership', 'स्वामित्व', 'मालकी'),
    ('opening_date', 'Opening Date', 'खुलने की तिथि', 'उघडल्याची तारीख'),
    ('closing_date', 'Closing Date', 'बंद होने की तिथि', 'बंद तारीख'),
    ('status', 'Status', 'स्थिति', 'स्थिती'),
    ('current_balance', 'Balance', 'शेष', 'शिल्लक'),
    ('interest_rate', 'Interest Rate', 'ब्याज दर', 'व्याज दर'),
    ('manual_account_no', 'Legacy Account No', 'पुराना खाता क्र.', 'जुना खाते क्र.'),
    ('folio_number', 'Folio No', 'फोलियो क्र.', 'फोलिओ क्र.'),
    ('ledger_number', 'Ledger No', 'खाता बही क्र.', 'खातेवही क्र.'),
]

DEPOSIT_MASTER_HEADERS = [
    ('fd_no', 'FD No', 'एफडी क्र.', 'एफडी क्र.'),
    ('member__member_no', 'Member No', 'सदस्य क्र.', 'सदस्य क्र.'),
    ('member__name', 'Member Name', 'सदस्य नाम', 'सदस्य नाव'),
    ('gl_head__code', 'GL Code', 'जीएल कोड', 'जीएल कोड'),
    ('deposit_amount', 'Deposit Amount', 'जमा राशि', 'ठेव रक्कम'),
    ('interest_rate', 'Interest Rate', 'ब्याज दर', 'व्याज दर'),
    ('start_date', 'Start Date', 'प्रारंभ तिथि', 'सुरुवात तारीख'),
    ('maturity_date', 'Maturity Date', 'परिपक्वता तिथि', 'मुदतपूर्ती तारीख'),
    ('tenure_days', 'Tenure (Days)', 'अवधि (दिन)', 'कालावधी (दिवस)'),
    ('maturity_amount', 'Maturity Amount', 'परिपक्वता राशि', 'मुदतपूर्ती रक्कम'),
    ('accrued_interest', 'Accrued Interest', 'अर्जित ब्याज', 'जमा व्याज'),
    ('status', 'Status', 'स्थिति', 'स्थिती'),
    ('certificate_no', 'Certificate No', 'प्रमाणपत्र क्र.', 'प्रमाणपत्र क्र.'),
    ('is_auto_renew', 'Auto Renew', 'ऑटो नवीकरण', 'स्वयं नूतनीकरण'),
    ('loan_against', 'Loan Against', 'ऋण के विरुद्ध', 'कर्ज तारण'),
]

RD_MASTER_HEADERS = [
    ('rd_no', 'RD No', 'आरडी क्र.', 'आरडी क्र.'),
    ('member__member_no', 'Member No', 'सदस्य क्र.', 'सदस्य क्र.'),
    ('member__name', 'Member Name', 'सदस्य नाम', 'सदस्य नाव'),
    ('gl_head__code', 'GL Code', 'जीएल कोड', 'जीएल कोड'),
    ('monthly_installment', 'Monthly Installment', 'मासिक किस्त', 'मासिक हप्ता'),
    ('interest_rate', 'Interest Rate', 'ब्याज दर', 'व्याज दर'),
    ('start_date', 'Start Date', 'प्रारंभ तिथि', 'सुरुवात तारीख'),
    ('maturity_date', 'Maturity Date', 'परिपक्वता तिथि', 'मुदतपूर्ती तारीख'),
    ('tenure_months', 'Tenure (Months)', 'अवधि (माह)', 'कालावधी (महिने)'),
    ('maturity_amount', 'Maturity Amount', 'परिपक्वता राशि', 'मुदतपूर्ती रक्कम'),
    ('status', 'Status', 'स्थिति', 'स्थिती'),
    ('default_count', 'Default Count', 'चूक गिनती', 'चूक संख्या'),
]

LOAN_MASTER_HEADERS = [
    ('loan_no', 'Loan No', 'कर्ज क्र.', 'कर्ज क्र.'),
    ('member__member_no', 'Member No', 'सदस्य क्र.', 'सदस्य क्र.'),
    ('member__name', 'Member Name', 'सदस्य नाम', 'सदस्य नाव'),
    ('loan_product__name', 'Product', 'उत्पाद', 'उत्पादन'),
    ('gl_head__code', 'GL Code', 'जीएल कोड', 'जीएल कोड'),
    ('applied_date', 'Applied Date', 'आवेदन तिथि', 'अर्ज तारीख'),
    ('applied_amount', 'Applied Amount', 'आवेदन राशि', 'अर्ज रक्कम'),
    ('approved_date', 'Approved Date', 'स्वीकृति तिथि', 'मंजुरी तारीख'),
    ('approved_amount', 'Approved Amount', 'स्वीकृत राशि', 'मंजूर रक्कम'),
    ('disbursed_date', 'Disbursed Date', 'वितरण तिथि', 'वितरण तारीख'),
    ('disbursed_amount', 'Disbursed Amount', 'वितरित राशि', 'वितरित रक्कम'),
    ('interest_rate', 'Interest Rate', 'ब्याज दर', 'व्याज दर'),
    ('tenure_months', 'Tenure (Months)', 'अवधि (माह)', 'कालावधी (महिने)'),
    ('emi_amount', 'EMI Amount', 'ईएमआई राशि', 'ईएमआय रक्कम'),
    ('outstanding_principal', 'Outstanding Principal', 'बकाया मूलधन', 'थकित मुद्दल'),
    ('outstanding_interest', 'Outstanding Interest', 'बकाया ब्याज', 'थकित व्याज'),
    ('overdue_amount', 'Overdue Amount', 'अतिदेय राशि', 'थकबाकी रक्कम'),
    ('overdue_days', 'Overdue Days', 'अतिदेय दिन', 'थकबाकी दिवस'),
    ('status', 'Status', 'स्थिति', 'स्थिती'),
    ('npa_category', 'NPA Category', 'एनपीए श्रेणी', 'एनपीए श्रेणी'),
    ('closure_date', 'Closure Date', 'बंद तिथि', 'बंद तारीख'),
]

SHARE_MASTER_HEADERS = [
    ('member__member_no', 'Member No', 'सदस्य क्र.', 'सदस्य क्र.'),
    ('member__name', 'Member Name', 'सदस्य नाम', 'सदस्य नाव'),
    ('share_count', 'Share Count', 'शेयर संख्या', 'भाग संख्या'),
    ('face_value_per_share', 'Face Value', 'अंकित मूल्य', 'दर्शनी मूल्य'),
    ('total_amount', 'Total Amount', 'कुल राशि', 'एकूण रक्कम'),
    ('purchase_date', 'Purchase Date', 'खरीद तिथि', 'खरेदी तारीख'),
    ('certificate_no', 'Certificate No', 'प्रमाणपत्र क्र.', 'प्रमाणपत्र क्र.'),
    ('status', 'Status', 'स्थिति', 'स्थिती'),
]

AGENT_MASTER_HEADERS = [
    ('agent_code', 'Agent Code', 'एजेंट कोड', 'एजंट कोड'),
    ('member__member_no', 'Member No', 'सदस्य क्र.', 'सदस्य क्र.'),
    ('member__name', 'Agent Name', 'एजेंट नाम', 'एजंट नाव'),
    ('savings_account__account_no', 'Savings Account', 'बचत खाता', 'बचत खाते'),
    ('commission_rate', 'Commission %', 'कमीशन %', 'कमिशन %'),
    ('joining_date', 'Joining Date', 'ज्वाइनिंग तिथि', 'सामील तारीख'),
    ('area', 'Area', 'क्षेत्र', 'क्षेत्र'),
    ('status', 'Status', 'स्थिति', 'स्थिती'),
    ('security_deposit_amount', 'Security Deposit', 'सुरक्षा जमा', 'सुरक्षा ठेव'),
]

PIGMMY_MASTER_HEADERS = [
    ('account_no', 'Account No', 'खाता क्र.', 'खाते क्र.'),
    ('member__member_no', 'Member No', 'सदस्य क्र.', 'सदस्य क्र.'),
    ('member__name', 'Member Name', 'सदस्य नाम', 'सदस्य नाव'),
    ('agent__agent_code', 'Agent Code', 'एजेंट कोड', 'एजंट कोड'),
    ('deposit_type', 'Deposit Type', 'जमा प्रकार', 'ठेव प्रकार'),
    ('installment_amount', 'Installment Amount', 'किस्त राशि', 'हप्ता रक्कम'),
    ('interest_rate', 'Interest Rate', 'ब्याज दर', 'व्याज दर'),
    ('opening_date', 'Start Date', 'प्रारंभ तिथि', 'सुरुवात तारीख'),
    ('maturity_date', 'Maturity Date', 'परिपक्वता तिथि', 'मुदतपूर्ती तारीख'),
    ('deposit_period_months', 'Tenure (Months)', 'अवधि (माह)', 'कालावधी (महिने)'),
    ('current_balance', 'Balance', 'शेष', 'शिल्लक'),
    ('total_deposited', 'Total Deposited', 'कुल जमा', 'एकूण ठेव'),
    ('status', 'Status', 'स्थिति', 'स्थिती'),
]

GUARANTOR_MASTER_HEADERS = [
    ('loan__loan_no', 'Loan No', 'कर्ज क्र.', 'कर्ज क्र.'),
    ('loan__member__member_no', 'Borrower No', 'कर्जदार क्र.', 'कर्जदार क्र.'),
    ('loan__member__name', 'Borrower Name', 'कर्जदार नाम', 'कर्जदार नाव'),
    ('guarantor_member__member_no', 'Guarantor No', 'जमानतदार क्र.', 'जामीनदार क्र.'),
    ('guarantor_member__name', 'Guarantor Name', 'जमानतदार नाम', 'जामीनदार नाव'),
    ('guarantee_amount', 'Guarantee Amount', 'गारंटी राशि', 'हमी रक्कम'),
    ('guarantor_share_account', 'Share Account', 'शेयर खाता', 'भाग खाते'),
]

NOMINEE_MASTER_HEADERS = [
    ('source', 'Source', 'स्रोत', 'स्रोत'),
    ('member_no', 'Member No', 'सदस्य क्र.', 'सदस्य क्र.'),
    ('account_number', 'Account No', 'खाता क्र.', 'खाते क्र.'),
    ('name', 'Nominee Name', 'नामांकित नाम', 'नामनिर्देशित नाव'),
    ('relation', 'Relation', 'संबंध', 'नाते'),
    ('dob', 'Date of Birth', 'जन्म तिथि', 'जन्म तारीख'),
    ('phone', 'Phone', 'फोन', 'फोन'),
    ('share_percentage', 'Share %', 'हिस्सा %', 'हिस्सा %'),
    ('nj_type', 'Type (N/J)', 'प्रकार (नॉमिनी/जॉइंट)', 'प्रकार (नॉमिनी/जॉइंट)'),
]

LEDGER_MASTER_HEADERS = [
    ('voucher_no', 'Voucher No', 'वाउचर क्र.', 'व्हाउचर क्र.'),
    ('entry_date', 'Date', 'तिथि', 'तारीख'),
    ('voucher_type', 'Type', 'प्रकार', 'प्रकार'),
    ('gl_code', 'GL Code', 'जीएल कोड', 'जीएल कोड'),
    ('gl_name', 'GL Head', 'जीएल खाता', 'जीएल खाते'),
    ('debit_amount', 'Debit', 'नामे', 'नावे'),
    ('credit_amount', 'Credit', 'जमा', 'जमा'),
    ('payment_mode', 'Mode', 'माध्यम', 'माध्यम'),
    ('narration', 'Narration', 'विवरण', 'वर्णन'),
    ('account_number', 'Account No', 'खाता क्र.', 'खाते क्र.'),
    ('cheque_no', 'Cheque No', 'चेक क्र.', 'चेक क्र.'),
    ('cheque_date', 'Cheque Date', 'चेक तिथि', 'चेक तारीख'),
    ('is_posted', 'Posted', 'पोस्ट', 'पोस्ट'),
]

CASHBOOK_MASTER_HEADERS = [
    ('gl_code', 'GL Code', 'जीएल कोड', 'जीएल कोड'),
    ('gl_name', 'GL Head', 'जीएल खाता', 'जीएल खाते'),
    ('entry_date', 'Date', 'तिथि', 'तारीख'),
    ('dr_cr', 'DR/CR', 'नामे/जमा', 'नावे/जमा'),
    ('payment_mode', 'Mode', 'माध्यम', 'माध्यम'),
    ('amount', 'Amount', 'राशि', 'रक्कम'),
    ('narration', 'Narration', 'विवरण', 'वर्णन'),
    ('voucher_no', 'Voucher No', 'वाउचर क्र.', 'व्हाउचर क्र.'),
    ('cheque_no', 'Cheque No', 'चेक क्र.', 'चेक क्र.'),
    ('is_posted', 'Posted', 'पोस्ट', 'पोस्ट'),
]

DAYEND_MASTER_HEADERS = [
    ('processing_date', 'Date', 'तिथि', 'तारीख'),
    ('status', 'Status', 'स्थिति', 'स्थिती'),
    ('cashbook_posted', 'Cashbook Posted', 'कॅशबुक पोस्ट', 'कॅशबुक पोस्ट'),
    ('run_by', 'Run By', 'द्वारा', 'द्वारे'),
    ('completed_at', 'Completed At', 'पूर्ण तिथि', 'पूर्ण तारीख'),
]


# ---------------------------------------------------------------------------
# Sheet definitions
# ---------------------------------------------------------------------------

EXPORT_SHEETS = [
    'head_master',
    'customer_master',
    'account_master',
    'deposit_master',
    'rd_master',
    'loan_master',
    'share_master',
    'agent_master',
    'pigmmy_master',
    'guarantor_master',
    'nominee_master',
    'ledger_master',
    'cashbook_master',
    'dayend_master',
]

SHEET_CONFIG = {
    'head_master': ('Head_master', 'Chart of Accounts', HEAD_MASTER_HEADERS),
    'customer_master': ('Customer_master', 'Members', CUSTOMER_MASTER_HEADERS),
    'account_master': ('Account_master', 'Savings Accounts', ACCOUNT_MASTER_HEADERS),
    'deposit_master': ('Deposit_master', 'Fixed Deposits', DEPOSIT_MASTER_HEADERS),
    'rd_master': ('RD_master', 'Recurring Deposits', RD_MASTER_HEADERS),
    'loan_master': ('Loan_master', 'Loans', LOAN_MASTER_HEADERS),
    'share_master': ('Share_master', 'Shares', SHARE_MASTER_HEADERS),
    'agent_master': ('Agent_master', 'Agents', AGENT_MASTER_HEADERS),
    'pigmmy_master': ('Pigmmy_master', 'Pigmmy Accounts', PIGMMY_MASTER_HEADERS),
    'guarantor_master': ('Guarantor_master', 'Guarantors', GUARANTOR_MASTER_HEADERS),
    'nominee_master': ('Nominee_master', 'Nominees', NOMINEE_MASTER_HEADERS),
    'ledger_master': ('Ledger_master', 'Ledger Entries', LEDGER_MASTER_HEADERS),
    'cashbook_master': ('Cashbook_master', 'Cashbook Entries', CASHBOOK_MASTER_HEADERS),
    'dayend_master': ('Dayend_master', 'Day-End Records', DAYEND_MASTER_HEADERS),
}


# ---------------------------------------------------------------------------
# Data fetchers — each returns an iterable of tuples matching its HEADERS
# ---------------------------------------------------------------------------


def _fmt(val):
    """Normalise a value for Excel output."""
    if val is None:
        return ''
    if isinstance(val, bool):
        return 'Yes' if val else 'No'
    if isinstance(val, (date, datetime)):
        return val
    return val


def _fetch_head_master():
    from apps.accounting.models import ChartOfAccounts

    qs = ChartOfAccounts.objects.select_related('parent').order_by('display_order', 'code')
    fields = [h[0] for h in HEAD_MASTER_HEADERS]
    for obj in qs.iterator():
        row = []
        for f in fields:
            if f == 'parent__code':
                row.append(obj.parent.code if obj.parent_id else '')
            else:
                row.append(_fmt(getattr(obj, f, '')))
        yield tuple(row)


def _fetch_customer_master():
    from apps.members.models import Member

    qs = Member.objects.select_related('introducer').order_by('member_no')
    fields = [h[0] for h in CUSTOMER_MASTER_HEADERS]
    for obj in qs.iterator():
        row = []
        for f in fields:
            if f == 'introducer__member_no':
                row.append(obj.introducer.member_no if obj.introducer_id else '')
            else:
                row.append(_fmt(getattr(obj, f, '')))
        yield tuple(row)


def _fetch_account_master():
    from apps.savings.models import SavingsAccount

    qs = SavingsAccount.objects.select_related('member', 'gl_head').order_by('account_no')
    for obj in qs.iterator():
        yield (
            obj.account_no,
            obj.member.member_no if obj.member_id else '',
            obj.member.name if obj.member_id else '',
            obj.gl_head.code if obj.gl_head_id else '',
            obj.gl_head.name if obj.gl_head_id else '',
            obj.account_type,
            obj.ownership_type,
            _fmt(obj.opening_date),
            _fmt(obj.closing_date),
            obj.status,
            obj.current_balance,
            obj.interest_rate,
            obj.manual_account_no,
            obj.folio_number,
            obj.ledger_number or '',
        )


def _fetch_deposit_master():
    from apps.deposits.models import FixedDeposit

    qs = FixedDeposit.objects.select_related('member', 'gl_head').order_by('fd_no')
    for obj in qs.iterator():
        yield (
            obj.fd_no,
            obj.member.member_no if obj.member_id else '',
            obj.member.name if obj.member_id else '',
            obj.gl_head.code if obj.gl_head_id else '',
            obj.deposit_amount,
            obj.interest_rate,
            _fmt(obj.start_date),
            _fmt(obj.maturity_date),
            obj.tenure_days,
            obj.maturity_amount,
            obj.accrued_interest,
            obj.status,
            obj.certificate_no,
            _fmt(obj.is_auto_renew),
            _fmt(obj.loan_against),
        )


def _fetch_rd_master():
    from apps.deposits.models import RecurringDeposit

    qs = RecurringDeposit.objects.select_related('member', 'gl_head').order_by('rd_no')
    for obj in qs.iterator():
        yield (
            obj.rd_no,
            obj.member.member_no if obj.member_id else '',
            obj.member.name if obj.member_id else '',
            obj.gl_head.code if obj.gl_head_id else '',
            obj.monthly_installment,
            obj.interest_rate,
            _fmt(obj.start_date),
            _fmt(obj.maturity_date),
            obj.tenure_months,
            obj.maturity_amount,
            obj.status,
            obj.default_count,
        )


def _fetch_loan_master():
    from apps.loans.models import LoanAccount

    qs = LoanAccount.objects.select_related('member', 'loan_product', 'gl_head').order_by('loan_no')
    for obj in qs.iterator():
        yield (
            obj.loan_no,
            obj.member.member_no if obj.member_id else '',
            obj.member.name if obj.member_id else '',
            obj.loan_product.name if obj.loan_product_id else '',
            obj.gl_head.code if obj.gl_head_id else '',
            _fmt(obj.applied_date),
            obj.applied_amount,
            _fmt(obj.approved_date),
            obj.approved_amount,
            _fmt(obj.disbursed_date),
            obj.disbursed_amount,
            obj.interest_rate,
            obj.tenure_months,
            obj.emi_amount,
            obj.outstanding_principal,
            obj.outstanding_interest,
            obj.overdue_amount,
            obj.overdue_days,
            obj.status,
            obj.npa_category,
            _fmt(obj.closure_date),
        )


def _fetch_share_master():
    from apps.shares.models import ShareHolding

    qs = ShareHolding.objects.select_related('member').order_by('member__member_no')
    for obj in qs.iterator():
        yield (
            obj.member.member_no if obj.member_id else '',
            obj.member.name if obj.member_id else '',
            obj.share_count,
            obj.face_value_per_share,
            obj.total_amount,
            _fmt(obj.purchase_date),
            obj.certificate_no,
            obj.status,
        )


def _fetch_agent_master():
    from apps.agents.models import Agent

    qs = Agent.objects.select_related('member', 'savings_account').order_by('agent_code')
    for obj in qs.iterator():
        yield (
            obj.agent_code,
            obj.member.member_no if obj.member_id else '',
            obj.member.name if obj.member_id else '',
            obj.savings_account.account_no if obj.savings_account_id else '',
            obj.commission_rate,
            _fmt(obj.joining_date),
            obj.area,
            obj.status,
            obj.security_deposit_amount,
        )


def _fetch_pigmmy_master():
    from apps.agents.models import PigmmyAccount

    qs = PigmmyAccount.objects.select_related('member', 'agent').order_by('account_no')
    for obj in qs.iterator():
        yield (
            obj.account_no,
            obj.member.member_no if obj.member_id else '',
            obj.member.name if obj.member_id else '',
            obj.agent.agent_code if obj.agent_id else '',
            obj.deposit_type,
            obj.installment_amount,
            obj.interest_rate,
            _fmt(obj.opening_date),
            _fmt(obj.maturity_date),
            obj.deposit_period_months,
            obj.current_balance,
            obj.total_deposited,
            obj.status,
        )


def _fetch_guarantor_master():
    from apps.loans.models import LoanGuarantor

    qs = LoanGuarantor.objects.select_related('loan', 'loan__member', 'guarantor_member').order_by('loan__loan_no')
    for obj in qs.iterator():
        yield (
            obj.loan.loan_no if obj.loan_id else '',
            obj.loan.member.member_no if obj.loan_id and obj.loan.member_id else '',
            obj.loan.member.name if obj.loan_id and obj.loan.member_id else '',
            obj.guarantor_member.member_no if obj.guarantor_member_id else '',
            obj.guarantor_member.name if obj.guarantor_member_id else '',
            obj.guarantee_amount,
            obj.guarantor_share_account,
        )


def _fetch_nominee_master():
    from apps.members.models import AccountNominee, MemberNominee

    for obj in MemberNominee.objects.select_related('member').order_by('member__member_no'):
        yield (
            'Customer',
            obj.member.member_no if obj.member_id else '',
            '',
            obj.name,
            obj.relation,
            _fmt(obj.dob),
            obj.phone,
            obj.share_percentage,
            '',
        )
    for obj in AccountNominee.objects.order_by('account_number'):
        yield (
            'Account',
            '',
            obj.account_number,
            obj.name,
            obj.relation,
            '',
            obj.phone,
            '',
            obj.nj_type,
        )


def _fetch_ledger_master():
    from apps.accounting.models import JournalLine

    qs = JournalLine.objects.select_related('journal_entry', 'journal_entry__branch', 'gl_account').order_by(
        'journal_entry__entry_date', 'journal_entry__voucher_no'
    )
    for obj in qs.iterator():
        je = obj.journal_entry
        yield (
            je.voucher_no,
            _fmt(je.entry_date),
            je.voucher_type,
            obj.gl_account.code if obj.gl_account_id else '',
            obj.gl_account.name if obj.gl_account_id else '',
            obj.debit_amount,
            obj.credit_amount,
            je.payment_mode,
            obj.narration or je.narration,
            obj.account_number,
            je.cheque_no,
            _fmt(je.cheque_date),
            _fmt(je.is_posted),
        )


def _fetch_cashbook_master():
    from apps.accounting.models import JournalEntry

    qs = (
        JournalEntry.objects.filter(is_posted=True, is_reversed=False)
        .prefetch_related('lines', 'lines__gl_account')
        .order_by('entry_date', 'voucher_no')
    )
    for je in qs.iterator(chunk_size=500):
        for line in je.lines.all():
            if line.debit_amount > 0:
                dr_cr = 'DR'
                amount = line.debit_amount
            else:
                dr_cr = 'CR'
                amount = line.credit_amount
            yield (
                line.gl_account.code if line.gl_account_id else '',
                line.gl_account.name if line.gl_account_id else '',
                _fmt(je.entry_date),
                dr_cr,
                je.payment_mode,
                amount,
                line.narration or je.narration,
                je.voucher_no,
                je.cheque_no,
                _fmt(je.is_posted),
            )


def _fetch_dayend_master():
    from apps.dayend.models import DayEndLog

    qs = DayEndLog.objects.select_related('run_by').order_by('processing_date')
    for obj in qs.iterator():
        yield (
            _fmt(obj.processing_date),
            obj.status,
            _fmt(obj.status == 'completed'),
            obj.run_by.username if obj.run_by_id else '',
            _fmt(obj.completed_at),
        )


SHEET_FETCHERS = {
    'head_master': _fetch_head_master,
    'customer_master': _fetch_customer_master,
    'account_master': _fetch_account_master,
    'deposit_master': _fetch_deposit_master,
    'rd_master': _fetch_rd_master,
    'loan_master': _fetch_loan_master,
    'share_master': _fetch_share_master,
    'agent_master': _fetch_agent_master,
    'pigmmy_master': _fetch_pigmmy_master,
    'guarantor_master': _fetch_guarantor_master,
    'nominee_master': _fetch_nominee_master,
    'ledger_master': _fetch_ledger_master,
    'cashbook_master': _fetch_cashbook_master,
    'dayend_master': _fetch_dayend_master,
}


# ---------------------------------------------------------------------------
# Main export function
# ---------------------------------------------------------------------------


def run_export(language='en', selected_sheets=None):
    """Build an openpyxl Workbook with all society data.

    Args:
        language: 'en', 'hi', or 'mr' — selects the header language.
        selected_sheets: list of sheet keys; None = all.

    Returns:
        An openpyxl.Workbook ready for saving / streaming.
    """
    li = LANG_INDEX.get(language, 0)
    wb = Workbook(write_only=True)

    sheets = selected_sheets or EXPORT_SHEETS

    for key in EXPORT_SHEETS:
        if key not in sheets:
            continue
        sheet_name, _label, headers = SHEET_CONFIG[key]
        ws = wb.create_sheet(title=sheet_name)

        # Header row
        header_row = [h[li + 1] for h in headers]
        ws.append(header_row)

        # Style header (write_only sheets allow styling via WriteOnlyCell)
        # We'll apply column widths after writing instead

        # Data rows
        fetcher = SHEET_FETCHERS[key]
        for row in fetcher():
            ws.append(list(row))

    if not wb.sheetnames:
        ws = wb.create_sheet(title='Empty')
        ws.append(['No sheets selected'])

    return wb


def run_export_styled(language='en', selected_sheets=None, progress_cb=None):
    """Like run_export but uses a normal (non-write-only) workbook so headers
    can be styled with bold font and blue fill, and column widths are auto-set."""
    li = LANG_INDEX.get(language, 0)
    wb = Workbook()
    if 'Sheet' in wb.sheetnames:
        del wb['Sheet']

    sheets = selected_sheets or EXPORT_SHEETS
    ordered = [k for k in EXPORT_SHEETS if k in sheets]
    total = len(ordered)

    for idx, key in enumerate(ordered):
        sheet_name, _label, headers = SHEET_CONFIG[key]
        if progress_cb:
            progress_cb(idx, total, _label)
        ws = wb.create_sheet(title=sheet_name)

        header_row = [h[li + 1] for h in headers]
        ws.append(header_row)

        for col_idx in range(1, len(header_row) + 1):
            cell = ws.cell(row=1, column=col_idx)
            cell.font = HEADER_FONT
            cell.fill = HEADER_FILL

        fetcher = SHEET_FETCHERS[key]
        for row in fetcher():
            ws.append(list(row))

        # Auto-width columns (sample first 50 rows)
        for col_idx, _hdr in enumerate(headers, 1):
            max_len = len(str(header_row[col_idx - 1]))
            for row_idx in range(2, min(ws.max_row + 1, 52)):
                val = ws.cell(row=row_idx, column=col_idx).value
                if val is not None:
                    max_len = max(max_len, min(len(str(val)), 40))
            ws.column_dimensions[get_column_letter(col_idx)].width = max_len + 3

    if not wb.sheetnames:
        ws = wb.create_sheet(title='Empty')
        ws.append(['No sheets selected'])

    return wb
