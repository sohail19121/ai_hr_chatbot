from odoo import http#type:ignore
from odoo.http import request#type:ignore

class AIChatbotController(http.Controller):

    @http.route('/chatbot/ui', auth='user', website=True)
    def chatbot_ui(self, **kwargs):
        return request.render('your_module_name.chatbot_widget_template', {})


# # -*- coding: utf-8 -*-
# import json
# import requests
# from odoo import http
# from odoo.http import request

# class AIHRChatbot(http.Controller):

#     @http.route('/chatbot/ask', type='json', auth='user')
#     def ask_chatbot(self, question):
#         # Step 1: Fetch employee data
#         employees = request.env['hr.employee'].sudo().search([])
#         employee_data = []
#         for emp in employees:
#             employee_data.append({
#                 'name': emp.name,
#                 'job_title': emp.job_title,
#                 'work_email': emp.work_email,
#                 'work_phone': emp.work_phone,
#                 'department': emp.department_id.name if emp.department_id else "",
#                 'manager': emp.parent_id.name if emp.parent_id else "",
#                 'gender': emp.gender,
#                 'birthday': str(emp.birthday),
#             })

#         # Step 2: Compose prompt
#         prompt = f"""
# You are an HR assistant AI. The user asked: "{question}"
# Here is the full list of employees in the system:
# {json.dumps(employee_data, indent=2)}
# Now respond to the question smartly using this data.
#         """

#         # Step 3: Call OpenRouter API (ChatGPT or any model)
#         headers = {
#             "Authorization": "Bearer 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",  # 🔑 <-- Replace with your OpenRouter key
#             "Content-Type": "application/json"
#         }

#         body = {
#             "model": "openai/gpt-3.5-turbo",  # or "mistralai/mistral-7b-instruct" etc.
#             "messages": [
#                 {"role": "system", "content": "You are an HR assistant."},
#                 {"role": "user", "content": prompt}
#             ]
#         }

#         try:
#             response = requests.post("https://openrouter.ai/api/v1/chat/completions",
#                                      headers=headers, json=body)
#             result = response.json()
#             reply = result['choices'][0]['message']['content']
#         except Exception as e:
#             reply = "Error: " + str(e)

#         return {'answer': reply}
