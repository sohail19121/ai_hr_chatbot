# models/ai_hr_chatbot_history.py

from odoo import models, fields, api, _ #type:ignore

class AIHRChatbotSession(models.Model):
    _name = 'ai.hr.chatbot.session'
    _description = 'AI HR Chatbot Session'
    _order = 'write_date desc'

    def _get_default_name(self):
        return _("New Chat")

    name = fields.Char(
        string="Session Topic",
        compute='_compute_name',
        store=True,
        readonly=True,
        default=_get_default_name
    )
    user_id = fields.Many2one('res.users', string="User", required=True)
    last_vague_query = fields.Text(string="Last Vague Query") #
    last_failed_query_id = fields.Many2one(
        'ai.hr.chatbot.feedback', 
        string="Last Failed Query", 
        help="Tracks the last interaction that the bot failed to understand, to capture a successful rephrase."
    )
    user_id = fields.Many2one(
        'res.users',
        string="User",
        required=True,
        default=lambda self: self.env.user,
        index=True
    )
    message_ids = fields.One2many(
        'ai.hr.chatbot.message',
        'session_id',
        string="Messages"
    )
    active = fields.Boolean(
        string="Active",
        default=True,
        help="A session is active until a new one is created by the user."
    )
    last_query_context = fields.Text(string="Last Query Context")
    pending_context = fields.Text(
        string="Pending Disambiguation Context",
        help="Stores the JSON context of a query that is awaiting user clarification."
    )

    @api.depends('message_ids')
    def _compute_name(self):
        for session in self.filtered(lambda s: s.name == self._get_default_name() and s.message_ids):
            first_user_message = self.env['ai.hr.chatbot.message'].search([
                ('session_id', '=', session.id),
                ('author', '=', 'user')
            ], order='create_date asc', limit=1)
            
            if first_user_message:
                session.name = first_user_message.content[:50]

class AIHRChatbotMessage(models.Model):
    _name = 'ai.hr.chatbot.message'
    _description = 'AI HR Chatbot Message'
    _order = 'create_date asc'

    session_id = fields.Many2one(
        'ai.hr.chatbot.session',
        string="Session",
        required=True,
        ondelete='cascade',
        index=True
    )
    author = fields.Selection(
        [('user', 'User'), ('bot', 'Bot')],
        string="Author",
        required=True
    )
    content = fields.Text(string="Content", required=True)
    message_format = fields.Selection(
        [('text', 'Plain Text'), ('markdown', 'Markdown')],
        default='text',
        string="Format"
    )
