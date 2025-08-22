# models/ai_hr_chatbot_learning.py
from odoo import models, fields

class AIHRChatbotLearning(models.Model):
    _name = 'ai.hr.chatbot.learning'
    _description = 'AI Chatbot Learned Query Shortcuts'
    _order = 'frequency desc'

    vague_query = fields.Text(
        string="Vague or Failed Query", 
        required=True, 
        index=True
    )
    corrected_intent_json = fields.Text(
        string="Corrected Intent (JSON)", 
        required=True
    )
    frequency = fields.Integer(
        string="Usage Frequency", 
        default=1,
        help="How many times this shortcut has been successfully used or confirmed."
    )
    last_used = fields.Datetime(
        string="Last Used", 
        default=fields.Datetime.now
    )

    _sql_constraints = [
        ('vague_query_uniq', 'unique(vague_query)', 'The vague query must be unique.')
    ]

    def _normalize_query(self, query_text):
        """ Normalizes the query to improve matching. """
        return query_text.lower().strip()