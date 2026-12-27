"""Optional SMTP transport. Never log passwords, tokens or user addresses."""
from dataclasses import dataclass
from email.message import EmailMessage
import os
import smtplib
import ssl
from urllib.parse import urlparse, quote

@dataclass(frozen=True)
class MailConfig:
    host:str
    port:int
    username:str
    password:str
    sender:str
    base_url:str
    use_ssl:bool


def config():
    host=os.getenv('SMTP_HOST','').strip()
    sender=os.getenv('SMTP_FROM','').strip()
    base=os.getenv('PUBLIC_BASE_URL','').strip().rstrip('/')
    if not host or not sender or not base:return None
    u=urlparse(base)
    if u.scheme!='https' and not (u.scheme=='http' and u.hostname in ('localhost','127.0.0.1','::1')):return None
    if not u.hostname or u.username or u.password or u.query or u.fragment:return None
    use_ssl=os.getenv('SMTP_SSL','0')=='1'
    try:port=int(os.getenv('SMTP_PORT','465' if use_ssl else '587'))
    except ValueError:return None
    if not 1<=port<=65535:return None
    return MailConfig(host,port,os.getenv('SMTP_USERNAME',''),os.getenv('SMTP_PASSWORD',''),sender,base,use_ssl)


def send_reset(cfg:MailConfig,recipient:str,token:str):
    # The token is in the fragment, never in the web server's URL logs.
    url=cfg.base_url+'/#new-password?token='+quote(token,safe='')
    message=EmailMessage();message['From']=cfg.sender;message['To']=recipient;message['Subject']='ScrimOps — восстановление пароля'
    message.set_content('Запрошено восстановление пароля ScrimOps. Ссылка действует 30 минут и используется один раз.\n\n'+url+'\n\nЕсли вы не запрашивали восстановление, просто проигнорируйте это письмо.')
    context=ssl.create_default_context()
    if cfg.use_ssl:
        with smtplib.SMTP_SSL(cfg.host,cfg.port,timeout=12,context=context) as smtp:
            if cfg.username:smtp.login(cfg.username,cfg.password)
            smtp.send_message(message)
    else:
        with smtplib.SMTP(cfg.host,cfg.port,timeout=12) as smtp:
            smtp.ehlo();smtp.starttls(context=context);smtp.ehlo()
            if cfg.username:smtp.login(cfg.username,cfg.password)
            smtp.send_message(message)
