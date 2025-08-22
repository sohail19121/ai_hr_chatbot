# -*- coding: utf-8 -*-
{
    'name': 'AI HR Chatbot',
    'version': '1.0',
    'category': 'Human Resources',
    'summary': 'ChatGPT powered HR chatbot using OpenRouter API',
    'description': 'A chatbot in Odoo to answer questions about employees using ChatGPT.',
    
    'depends': [
        'mail',
        'mail_bot',
        'base', 
        'hr',
        'hr_holidays',  
        'hr_payroll',    
        ],
    'data': [
        'security/ir.model.access.csv',
        'views/ai_hr_chatbot_settings.xml',
    ],

'assets': {
    'web.assets_backend': [
        'ai_hr_chatbot/static/src/css/chatbot_fab.css',
        # 'ai_hr_chatbot/static/src/components/chatbot_fab/chatbot_fab.xml',
        'ai_hr_chatbot/static/src/components/chatbot_fab/chatbot_window.js',
        'ai_hr_chatbot/static/src/components/chatbot_fab/chatbot_fab.js',
        'ai_hr_chatbot/static/src/patch/action_container_patch.js',
    ],
   
},
    'installable': True,
    'application': True,
    'auto_install': False,
}
