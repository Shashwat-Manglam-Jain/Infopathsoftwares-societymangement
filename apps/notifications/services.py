import logging
import re
import uuid

from django.conf import settings

from .models import NotificationTemplate, SMSLog

logger = logging.getLogger(__name__)


def render_template(template_name, context_dict):
    try:
        template = NotificationTemplate.objects.get(name=template_name, is_active=True)
    except NotificationTemplate.DoesNotExist:
        logger.warning('Notification template "%s" not found or inactive.', template_name)
        return None

    text = template.template_text
    for key, value in context_dict.items():
        text = text.replace('{{' + key + '}}', str(value))

    unresolved = re.findall(r'\{\{(\w+)\}\}', text)
    if unresolved:
        logger.warning('Unresolved placeholders in template "%s": %s', template_name, unresolved)

    return text


def send_sms(phone, message, member=None, message_type='custom'):
    message_id = f'MSG-{uuid.uuid4().hex[:10].upper()}'
    log = SMSLog.objects.create(
        member=member,
        phone_number=phone,
        message_type=message_type,
        message_text=message,
        status='queued',
        provider_message_id=message_id,
    )

    try:
        if getattr(settings, 'SMS_BACKEND', 'console') == 'console':
            logger.info('SMS [console] to %s: %s', phone, message)
            log.status = 'sent'
        else:
            # Production: integrate MSG91 or other provider here
            # import requests
            # response = requests.post(
            #     'https://control.msg91.com/api/v5/flow/',
            #     headers={'authkey': settings.SMS_API_KEY},
            #     json={...}
            # )
            # log.provider_message_id = response.json().get('request_id')
            log.status = 'sent'

        log.save()
    except Exception as e:
        log.status = 'failed'
        log.error_message = str(e)
        log.save()
        logger.exception('Failed to send SMS to %s', phone)

    return log


def send_emi_reminder(member, loan_no, emi_amount, due_date):
    context = {
        'member_name': member.name,
        'loan_no': loan_no,
        'amount': f'{emi_amount:,.2f}',
        'due_date': due_date.strftime('%d-%m-%Y'),
    }
    message = render_template('emi_reminder', context)
    if message and member.phone:
        return send_sms(member.phone, message, member=member, message_type='emi_reminder')
    return None


def send_fd_maturity_alert(member, fd_no, maturity_date, maturity_amount):
    context = {
        'member_name': member.name,
        'fd_no': fd_no,
        'maturity_date': maturity_date.strftime('%d-%m-%Y'),
        'maturity_amount': f'{maturity_amount:,.2f}',
    }
    message = render_template('fd_maturity', context)
    if message and member.phone:
        return send_sms(member.phone, message, member=member, message_type='fd_maturity')
    return None
