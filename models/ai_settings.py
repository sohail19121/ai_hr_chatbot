from odoo import models, fields#type:ignore

class ResConfigSettings(models.TransientModel):
    _inherit = 'res.config.settings'

    # Master switch for the feature
    ai_hr_chatbot_enabled = fields.Boolean(
        string="Enable AI HR Chatbot",
        config_parameter='ai_hr_chatbot.enabled'
    )

    # Your existing fields
    ai_api_key = fields.Char(
        string='AI API Key',
        config_parameter='ai_hr_chatbot.api_key',
        help="Your API key for the AI service."
    )

    
    ai_model_id = fields.Many2one(
        'ai.hr.chatbot.model',
        string="AI Model",
        config_parameter='ai_hr_chatbot.model_id',
        help="Choose which AI model to use."
    )
    
class AiHrChatbotModel(models.Model):
    _name = 'ai.hr.chatbot.model'
    _description = 'AI HR Chatbot Models'

    name = fields.Char(string="Model Name", required=True)
    description = fields.Text(string="Description")