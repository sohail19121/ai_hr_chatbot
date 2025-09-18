# FINAL HYBRID RAG VERSION: This controller uses different logic based on the user's role.
# - For Admins/HR Managers: It uses a full RAG approach, allowing the LLM to select any field
#   from a user-friendly list of labels, providing a fully automatic experience.
# - For Regular Employees: It uses a safer, topic-based RAG to limit data access and ensure reliability.

from odoo import models, fields, api, _#type: ignore
from odoo.exceptions import AccessError#type: ignore
import requests
import json,ast
import calendar 
import matplotlib
matplotlib.use('Agg') # CRITICAL: Use non-interactive backend for server
import matplotlib.pyplot as plt
from collections import defaultdict
import numpy as np
import io
import base64
from dateutil.relativedelta import relativedelta 
import re
from datetime import datetime, date, timedelta
from pytz import timezone
import logging
from markupsafe import Markup, escape

_logger = logging.getLogger(__name__)

class AIHRChatbot(models.Model):
    _name = 'ai.hr.chatbot'
    _description = 'AI HR Chatbot Controller (Hybrid RAG Architecture)'

    # --- 1. Configuration & Security ---
    def _get_api_key(self):
        return self.env['ir.config_parameter'].sudo().get_param('ai_hr_chatbot.api_key', '')

    def _get_ai_model(self):
        model_id = self.env['ir.config_parameter'].sudo().get_param('ai_hr_chatbot.model_id')
        if model_id:
            model = self.env['ai.hr.chatbot.model'].browse(int(model_id))
            return model.name
        return "mistral-small-latest"
    
    def _is_hr_manager(self):
        print("Checking if the current user is an HR Manager or Admin.ssss..")
        print(f"Current User ID: {self.env.uid}")
        print(f"User Groups: {self.env.user.groups_id.mapped('name')}")
        print(f"User HR Manager Group: {self.env.user.has_group('hr.group_hr_manager')}")
        print(f"User System Group: {self.env.user.has_group('base.group_system')}")
        return self.env.user.has_group('hr.group_hr_manager') or self.env.user.has_group('base.group_system')
    
    def _is_manager_of(self, target_employee):
        """Checks if the current user is the direct manager of the target employee."""
        current_employee = self._get_current_employee()
        # Return False if we can't identify the current user or the target employee's manager
        if not current_employee or not target_employee or not target_employee.parent_id:
            return False
        # Return True if the current user's employee ID matches the target's manager ID
        return current_employee.id == target_employee.parent_id.id
    def _is_a_manager(self):
        """Checks if the current user is a manager of any employee."""
        current_employee = self._get_current_employee()
        if not current_employee:
            return False
        # The 'child_ids' field in Odoo lists all direct reports. If it's not empty, they are a manager.
        return bool(current_employee.child_ids)

    def _get_current_employee(self):
        return self.env['hr.employee'].search([('user_id', '=', self.env.uid)], limit=1)

    def _get_public_fields(self):
        return ['name', 'work_email', 'work_phone', 'job_title', 'department_id', 'parent_id']
    # Add this new function to Section 1

    def _get_self_updatable_fields(self):
        """
        SECURITY: Returns a dictionary of 'Field Label': 'technical_field_name' 
        for fields that users are allowed to update on their own profile.
        This acts as a strict whitelist.
        """
        return {
            'Mobile': 'mobile_phone',
            'Work Mobile': 'work_phone',
            'Private Email': 'private_email',
            'Emergency Contact': 'emergency_contact',
            'Emergency Phone': 'emergency_phone',
            'Home Address': 'private_street',
            # Add any other fields you deem safe for self-service updates
        }
    # In your ai_hr_chatbot.py, replace this entire function
    def _get_viewable_employees(self):
        """
        Determines which employees the current user is allowed to view.
        - Admins/HR can see everyone.
        - Managers can now SEE everyone in the directory, but field-level access
        is still restricted to their team for non-public data.
        - Regular employees can only see their own data.
        """
        # If the user is an HR Manager or a general manager, they can see everyone in the directory.
        # The actual data they can retrieve per employee is handled later.
        if self._is_hr_manager() or self._is_a_manager():
            return self.env['hr.employee'].sudo().search([])

        # This logic now only applies to non-manager regular employees
        current_employee = self._get_current_employee()
        if not current_employee:
            return self.env['hr.employee'].browse() # Return empty recordset

        # Regular employees can only see themselves.
        return current_employee
    
    # def _get_viewable_employees(self):
    #     print("Determining viewable employees for the current user...")
    #     """
    #     Determines which employees the current user is allowed to view.
    #     - Admins/HR can see everyone.
    #     - Managers can see their own data and their direct reports.
    #     - Regular employees can only see their own data.
    #     """
    #     # If the user is an HR Manager or Admin, they can see everyone
    #     if self._is_hr_manager():
    #         print("HR Manager or Admin detected, returning all employees.")
    #         return self.env['hr.employee'].sudo().search([])
    #     print("Regular employee or manager detected, filtering viewable employees...")
    #     current_employee = self._get_current_employee()
    #     print(f"Current Employee: {current_employee.name if current_employee else 'None'}")
    #     if not current_employee:
    #         print("No current employee found for the user, returning empty list.")
    #         return self.env['hr.employee'].browse() # Return empty list

    #     # Start the list with the manager's own record
    #     print(f"Current Employee ID: {current_employee.id}")
    #     viewable_employees = current_employee
    #     print(f"Initial viewable employees: {viewable_employees.mapped('name')}")
    #     # Find all employees whose 'parent_id' is the current employee
    #     subordinates = self.env['hr.employee'].sudo().search([('parent_id', '=', current_employee.id)])
    #     print(f"Subordinates found: {subordinates.mapped('name')}")

    #     # Add the subordinates to the list
    #     viewable_employees |= subordinates
    #     # print(f"Final viewable employees: {viewable_employees.mapped('name')}")

    #     return viewable_employees


    # --- 2. Main Chatbot Logic (HYBRID RAG) ---
    @api.model
    def get_chatbot_response(self, question, session_id=None):
        if not question or not isinstance(question, str):
            return {'response': self._format_text_as_html("Invalid question provided.")}

        session = self._get_or_create_session(session_id)
        self.env['ai.hr.chatbot.message'].create({'session_id': session.id, 'author': 'user', 'content': question, 'message_format': 'text'})

        bot_response = ""
        try:
            # --- NEW: Check if we are in the middle of a disambiguation ---
            if session.pending_context:
                bot_response = self._resolve_disambiguation(session, question)
            else:
                # --- Original role-based routing ---
                if self._is_hr_manager() or self._is_a_manager():
                    # Pass the session object to the handler
                    bot_response = self._handle_admin_request(question, session)
                else:
                    bot_response = self._handle_employee_request(question, session)

        except (requests.RequestException, json.JSONDecodeError, ValueError) as e:
            _logger.error(f"RAG Pipeline Failed: {e}")
            bot_response = self._format_text_as_html("❌ I'm sorry, I'm having trouble connecting to my AI services right now.")
            if session: session.write({'pending_context': None})

        new_message = self.env['ai.hr.chatbot.message'].create({'session_id': session.id, 'author': 'bot', 'content': bot_response, 'message_format': 'markdown'})
        return {'response': bot_response, 'session_id': session.id, 'message_id': new_message.id}

    # In your ai_hr_chatbot.py file, replace this entire function

    def _resolve_disambiguation(self, session, user_choice):
        """
        Handles the user's clarification after being presented with multiple options.
        MODIFIED: Now acts as a router based on the original intent.
        """
        context = json.loads(session.pending_context)
        options = context.get('options', [])
        intent_data = context.get('intent_data', {})
        original_intent = intent_data.get('intent')

        chosen_employee_id = None
        user_choice_lower = user_choice.lower()

        for i, option in enumerate(options):
            if user_choice_lower in option['name'].lower() or user_choice_lower == str(i+1):
                chosen_employee_id = option['id']
                break
                
        if chosen_employee_id:
            # MATCH FOUND
            employee = self.env['hr.employee'].sudo().browse(chosen_employee_id)
            
            # 1. Clear the context from the session now that we're done
            session.write({'pending_context': None})
            
            # --- 2. NEW ROUTER LOGIC: Call the correct final function ---
            if original_intent == 'get_leave_balance':
                # If the original request was for leave balance, run that specific logic
                balance_text = self._get_leave_balance_as_text(employee)
                response = f"Here is the leave balance for **{employee.name}**:\n{balance_text}"
                return Markup(response.replace('\n', '<br/>'))
            
            elif original_intent == 'get_attendance_report':
                # If the original request was for attendance, run that logic
                return self._fetch_and_format_attendance_report(employee, intent_data)
            
            elif original_intent == 'get_timesheet_report': # <<< FIX ADDED HERE
                # If the original request was for a timesheet, run that logic
                return self._generate_timesheet_report(employee, intent_data)

            elif original_intent == 'get_project_info': # <<< FIX ADDED HERE
                # If the original request was for project info, run that logic
                # We must update the intent data with the chosen ID to prevent a loop
                intent_data['chosen_project_id'] = chosen_employee_id # In this context, it's a project ID
                return self._handle_project_query(session, question, intent_data)


            # The default case for all other queries like "details of..."
            else: # Assumes get_employee_data
                return self._execute_single_employee_query(
                    employee,
                    context.get('original_question'),
                    intent_data
                )
        else:
            # NO MATCH FOUND
            session.write({'pending_context': None})
            return self._format_text_as_html("I didn't understand your selection. Let's start over. What would you like to know?")
               

    # --- 3. Role-Based Handlers ---

    # Replace the old _handle_admin_request with this one

   # Note the new 'session' argument
# In your ai_hr_chatbot.py, replace the entire _handle_admin_request function with this corrected code.

    # In your ai_hr_chatbot.py, replace the entire _handle_admin_request function with this new version

# In your ai_hr_chatbot.py, replace this entire function
    def _handle_admin_request(self, question, session):
        """
        Handles privileged user requests using conversational history for context.
        """
        print("--- RUNNING LATEST VERSION OF _handle_admin_request ---") # Add this line
        # --- ADD THIS NEW BLOCK AT THE TOP ---
        # Quick check for simple greetings to reset the context.
        simple_greetings = ['hi', 'hello', 'hey', 'good morning', 'good afternoon', 'good evening']
        # We clean the input to match against the list (e.g., "hi!" becomes "hi")
        if question.lower().strip().rstrip('.,?!') in simple_greetings:
            return self.handle_greeting()
        # --- END OF NEW BLOCK ---

        # --- 1. Fetch recent chat history to provide context ---
        history_messages = self.env['ai.hr.chatbot.message'].search(
            [('session_id', '=', session.id), ('id', '!=', self.env.context.get('last_message_id'))],
            order='create_date desc',
            limit=4
        )
        clean_history = []
        for msg in reversed(history_messages):
            # Use regex to strip HTML tags from the content
            clean_content = re.sub(r'<.*?>', '', msg.content)
            clean_history.append(f"{msg.author.capitalize()}: {clean_content}")
        history_str = "\n".join(clean_history)

        # --- 2. Get intent, now with history for context ---
        intent_data = self._get_llm_intent_and_fields(question, history=history_str)
       

        intent = intent_data.get('intent')
        print(f"--- DEBUG: AI Intent with History --- > {intent_data}")
        intent = intent_data.get('intent')
        print(f"--- DEBUG: AI Intent with History --- > {intent_data}")

        # --- 3. Main Router ---
        response = None
        # ... (all the specific intent handlers like 'get_leave_report' remain the same)
        if intent == 'follow_up_request':
            response = self._handle_follow_up_request(session, intent_data)
        elif intent == "greet":
            response = "Hello! How can I help you with HR today?"
        elif intent == 'get_leave_report':
            response = self._handle_leave_report_query(intent_data)
        elif intent == 'get_attendance_report':
            response = self._handle_attendance_query(question, session, intent_data)
        elif intent == 'get_company_policy':
            response = self._handle_policy_query()
        elif intent == 'get_employment_duration':  # <<< ADD THIS BLOCK
            response = self._handle_employment_duration_query(intent_data)
        elif intent == 'get_leave_balance':
            response = self._handle_leave_balance_query(question, session, intent_data)
        elif intent == 'get_employees_by_job':
            response = self._handle_job_title_query(session,intent_data)
        elif intent == 'get_missing_timesheet_report':
            response = self._handle_missing_timesheet_report(intent_data)
        elif intent == 'get_attendance_analysis':
            response = self._handle_attendance_analysis_query(intent_data)
        elif intent == 'get_visual_report':
            response = self._handle_visual_report_query(question, session, intent_data)
        elif intent == 'request_leave':
            response = self._handle_leave_request(intent_data)
        elif intent == 'get_payslip_info':
            response = self._handle_payslip_query(intent_data)
        elif intent == 'update_info':
            response = self._handle_update_info_request(intent_data)
        elif intent == 'get_team_report':
            response = self._handle_team_report_query(question, intent_data)
        elif intent == 'get_timesheet_report':
            response = self._handle_timesheet_query(question, session, intent_data)
        elif intent == 'get_timesheet':
            response = self._handle_timesheet(question, session, intent_data)
        elif intent == 'get_project_info':
            response = self._handle_project_query(question, session, intent_data)
        elif intent == 'greeting':
            response = self.handle_greeting()
        # [ADD THIS CORRECTED BLOCK]
        # [REPLACE your old 'get_employee_data' block with THIS one]
        elif intent == 'get_employee_data':
            scope = intent_data.get('scope')
            
            # If the AI explicitly says the scope is all employees, route to that function
            if scope == 'all_employees':
                response = self._handle_all_employees_query(question, intent_data)
            else:
                # Otherwise, proceed with the logic for a single employee
                employee_name = intent_data.get('employee_name')
                if not employee_name:
                    return self._format_text_as_html("I'm not sure who you're asking about. Please specify an employee's name.")

                # Find the employee and check for permissions
                accessible_matches = None
                if employee_name == 'self':
                    accessible_matches = self._get_current_employee()
                    if not accessible_matches:
                        return self._format_text_as_html("I couldn't find an employee record linked to your user account.")
                else:
                    viewable_employees = self._get_viewable_employees()
                    all_employees_matched = self.env['hr.employee'].sudo().search([('name', 'ilike', employee_name)])
                    
                    if not all_employees_matched:
                        return self._format_text_as_html(f"Sorry, I couldn't find any employee in the company named '{escape(employee_name)}'.")

                    accessible_matches = all_employees_matched.filtered(lambda emp: emp in viewable_employees)

                    if not accessible_matches:
                        return self._format_text_as_html(f"Sorry, you do not have permission to view information for '{escape(employee_name)}'.")

                # For vague queries like "details of...", set the default fields to show
                if intent_data.get('is_vague_query'):
                    intent_data['fields_to_retrieve'] = ['Work Email', 'Work Phone', 'Job Title', 'Department', 'Manager']
                
                if len(accessible_matches) > 1:
                    response = self._initiate_disambiguation(session, question, accessible_matches, intent_data)
                elif accessible_matches:
                    response = self._execute_single_employee_query(accessible_matches, question, intent_data)
                else:
                    response = self._format_text_as_html(f"Sorry, I couldn't find an employee named '{escape(employee_name)}' that you have access to.")
                    
        return response
                
    
    # In your ai_hr_chatbot.py, replace the entire _handle_leave_report_query function
    # Add this NEW function in Section 3
    def _handle_follow_up_request(self, session, intent_data):
        """
        Handles a follow-up question by loading context from the previous query.
        """
        if not session.last_query_context:
            return self._format_text_as_html("I'm not sure what you're referring to. Please ask your full question again.")

        try:
            # 1. Load the context from the last query
            last_intent = json.loads(session.last_query_context)
            original_intent = last_intent.get('intent')
            
            # 2. Get the requested change from the new follow-up query
            new_format = intent_data.get('new_format_request')
            if new_format:
                last_intent['report_format'] = new_format # Update the format

            # 3. Re-route to the original handler with the MODIFIED context
            if original_intent == 'get_employees_by_job':
                return self._handle_job_title_query(session, last_intent)
            elif original_intent == 'get_leave_report':
                 return self._handle_leave_report_query(session, last_intent)
            # (You can add more intents here that can be followed-up on)
            else:
                return self._format_text_as_html("I can't perform that follow-up action on the previous question.")

        except (json.JSONDecodeError, TypeError):
            return self._format_text_as_html("I seem to have lost the context of our conversation. Please ask your full question again.")

   # In your ai_hr_chatbot.py, replace this entire function
    def _handle_leave_report_query(self, intent_data):
        """
        Handles a query to find employees who are either on approved leave or absent
        on a specific day.
        -- MODIFIED to respect manager's visibility limits --
        """
        date_str = intent_data.get('date_str', 'today')
        report_format = intent_data.get('report_format', 'list')

        start_date, end_date = self._parse_date_range(date_str)

        if not start_date or start_date != end_date:
            return self._format_text_as_html("Please specify a single day to check for absences.")

        report_date = start_date
        period_str = f"on {report_date.strftime('%B %d, %Y')}"

        first_employee = self.env['hr.employee'].sudo().search(
        [('company_id', '=', self.env.company.id)],
        order='create_date asc',
        limit=1
        )
        if first_employee and report_date < first_employee.create_date.date():
            return self._format_text_as_html(
                f"I cannot provide information for {period_str} because no records exist from that time.And the Company founded  in 2018 and  The earliest records start around {first_employee.create_date.strftime('%B %Y')}."
            )
        # --- NEW FIX STARTS HERE ---
        # 1. Get the list of employees the current user is allowed to see.
        viewable_employees = self._get_viewable_employees()
        if not viewable_employees:
            return self._format_text_as_html("I couldn't identify any employees you have permission to view.")
        
        viewable_employee_ids = viewable_employees.ids
        # --- END OF NEW FIX ---

        # 2. Find employees ON LEAVE from the viewable list.
        leaves = self.env['hr.leave'].sudo().search([
            ('state', '=', 'validate'),
            ('request_date_from', '<=', report_date),
            ('request_date_to', '>=', report_date),
            ('employee_id', 'in', viewable_employee_ids)  # <<< FIX: Filter by viewable employees
        ])
        employees_on_leave = leaves.mapped('employee_id')
        on_leave_details = {
            leave.employee_id.id: f"{leave.employee_id.name} (On Leave: {leave.holiday_status_id.name})"
            for leave in leaves
        }

        # 3. Find employees who were ABSENT from the viewable list.
        absent_employees_details = {}
        attendances = self.env['hr.attendance'].sudo().search([
            ('check_in', '>=', datetime.combine(report_date, datetime.min.time())),
            ('check_in', '<=', datetime.combine(report_date, datetime.max.time())),
            ('employee_id', 'in', viewable_employee_ids) # <<< FIX: Filter by viewable employees
        ])
        present_employee_ids = attendances.mapped('employee_id').ids
        
        # Check only viewable employees for absence
        employees_to_check_for_absence = viewable_employees - employees_on_leave
        
        for emp in employees_to_check_for_absence:
            if emp.id not in present_employee_ids:
                expected_days = self._get_expected_working_dates(emp, report_date, report_date)
                if expected_days:
                    absent_employees_details[emp.id] = f"{emp.name} (Absent)"

        # --- 4. Build the response (this logic remains the same) ---
        total_not_present = len(on_leave_details) + len(absent_employees_details)

        if report_format == 'count':
            if total_not_present == 0:
                return self._format_text_as_html(f"Everyone in your team was present {period_str}. There were **0** employees on leave or absent.")
            return self._format_text_as_html(f"There were **{total_not_present}** employees in your team on leave or absent {period_str}.")

        if total_not_present == 0:
            return self._format_text_as_html(f"✅ It appears everyone in your team was present {period_str}.")

        html_parts = [f"<p>Here is the list of your team members who were not present {period_str}:</p>"]
        html_parts.append("<ul style='list-style-type: disc; margin-left: 20px;'>")
        
        all_details = {**on_leave_details, **absent_employees_details}
        for _, detail_text in sorted(all_details.items(), key=lambda item: item[1]):
            html_parts.append(f"<li><strong>{escape(detail_text)}</strong></li>")

        html_parts.append("</ul>")
        return Markup("".join(html_parts))

    def _handle_all_employees_query(self, question, intent_data):
        """
        Handles queries that apply to all employees.
        -- MODIFIED to handle simple, single-field lists directly for better formatting --
        """
        requested_labels = intent_data.get('fields_to_retrieve', [])
        if not requested_labels:
            # A vague query like "tell me about everyone" should still go to the LLM for a summary.
            # The LLM will use the default fields defined in _handle_admin_request.
            all_employees = self._get_viewable_employees()
            default_fields = ['work_email', 'work_phone', 'job_title', 'department_id', 'parent_id']
            all_data = [self._retrieve_employee_data(emp, default_fields) for emp in all_employees]
            return self._generate_response_from_data(question, all_data)

        field_map = self._get_field_label_map()
        requested_fields = [field_map.get(label) for label in requested_labels if label in field_map]
        all_employees = self._get_viewable_employees()

        # --- NEW LOGIC: If it's a simple request for ONE field, format it directly ---
        if len(requested_fields) == 1:
            print("yes for 1 employee------>")
            field_label = requested_labels[0]
            field_tech_name = requested_fields[0]
            
            # Collect all the values for the requested field
            list_of_values = []
            for employee in all_employees:
                if hasattr(employee, field_tech_name):
                    value = getattr(employee, field_tech_name)
                    if value:
                        # For relational fields (like a manager), get the display name
                        if isinstance(value, models.BaseModel):
                            list_of_values.append(value.display_name)
                        else:
                            list_of_values.append(value)
            
            if not list_of_values:
                return self._format_text_as_html(f"I couldn't find any data for '{escape(field_label)}' for any employees.")

            # Sort the list alphabetically for a clean presentation
            print("List of values", list_of_values)
            list_of_values.sort()

            # Build a clean HTML responsea
            html_parts = [
                f"<p>Here is the list of all employees in the company:</p>",
                "<ol style='list-style-type: disc; margin-left: 20px;'>"
            ]
            for item in list_of_values:
                html_parts.append(f"<li>{escape(str(item))}</li>")
            html_parts.append("</ol>")
            print("htmp part-======>", html_parts)
            
            return Markup("".join(html_parts))

        # --- ORIGINAL LOGIC: For complex, multi-field queries, use the LLM ---
        all_data = []
        for employee in all_employees:
            employee_data = self._retrieve_employee_data(employee, requested_fields)
            if any(field in employee_data for field in requested_labels):
                all_data.append(employee_data)

        return self._generate_response_from_data(question, all_data)

    # def _handle_all_employees_query(self, question, intent_data):
    #     """Handles queries that apply to all employees."""
    #     requested_labels = intent_data.get('fields_to_retrieve', [])
    #     if not requested_labels:
    #         return self._format_text_as_html("I can't answer that because I'm not sure what information you're looking for.")

    #     field_map = self._get_field_label_map()
    #     requested_fields = [field_map.get(label) for label in requested_labels if label in field_map]

    #     # Get all employees the admin is allowed to see
    #     all_employees = self._get_viewable_employees()
        
        
    #     all_data = []
    #     for employee in all_employees:
    #         # For each employee, get the requested data
    #         employee_data = self._retrieve_employee_data(employee, requested_fields)
    #         # We only want to include employees who actually have the requested data
    #         # This filters out people for whom the field is empty.
    #         if any(field in employee_data for field in requested_labels):
    #             all_data.append(employee_data)

    #     # Pass the compiled list of data to the final response generator
    #     return self._generate_response_from_data(question, all_data)
    
    # Add this new function in Section 3 (Role-Based Handlers)

    # In your ai_hr_chatbot.py file, replace this entire function

# In your ai_hr_chatbot.py file, replace this entire function
    def _handle_team_report_query(self, question, intent_data):
        """
        Handles analytical report queries for a manager's team.
        -- MODIFIED to include leave balance summary --
        """
        report_type = intent_data.get('report_type')

        manager_employee = self._get_current_employee()
        if not manager_employee or not manager_employee.child_ids:
            return self._format_text_as_html("I can't generate a team report because you do not appear to be a manager with direct reports.")
        
        team_members = manager_employee.child_ids

        if report_type == 'attendance_summary':
            # ... (your existing attendance summary logic remains unchanged here) ...
            # (For brevity, I'm omitting the existing code block)
            return # return the attendance table

        # <<< NEW LOGIC BLOCK for leave balance report >>>
        elif report_type == 'leave_balance':
            # Get all unique leave types relevant to the team
            all_allocations = self.env['hr.leave.allocation'].sudo().search([
                ('employee_id', 'in', team_members.ids),
                ('state', '=', 'validate')
            ])
            if not all_allocations:
                return self._format_text_as_html("I couldn't find any leave balance data for your team.")
                
            leave_types = all_allocations.mapped('holiday_status_id')
            
            # Build the table header
            html_table = [
                "<p>Here is the leave balance summary for your team:</p>",
                "<table class='o_list_view table table-condensed table-striped'>",
                "<thead><tr><th style='width: 30%;'>Employee Name</th>"
            ]
            for lt in leave_types:
                html_table.append(f"<th class='text-center'>{escape(lt.name)}</th>")
            html_table.append("</tr></thead><tbody>")

            # Get balance for each team member
            for member in team_members:
                html_table.append(f"<tr><td>{escape(member.name)}</td>")
                balances_text = self._get_leave_balance_as_text(member)
                
                # Create a dictionary of balances for easy lookup
                balance_map = {}
                for line in balances_text.split('\n'):
                    if ':' in line:
                        name, balance = line.split(':', 1)
                        balance_map[name.strip().lstrip('- ')] = float(balance.strip().split()[0])

                for lt in leave_types:
                    balance = balance_map.get(lt.name, 0.0)
                    html_table.append(f"<td class='text-center'>{balance:.1f}</td>")
                html_table.append("</tr>")
                
            html_table.append("</tbody></table>")
            return Markup("".join(html_table))

        else:
            return self._format_text_as_html(f"I'm sorry, I don't know how to generate a '{escape(report_type)}' report for your team yet.")

    def _handle_update_info_request(self, intent_data):
        """Handles a request from a user to update their own information."""
        field_label = intent_data.get('field_to_update')
        new_value = intent_data.get('new_value')

        if not field_label or not new_value:
            return self._format_text_as_html("I'm missing some information. Please tell me what you want to update and what the new value is.")

        # --- 1. Get the list of fields that are allowed to be updated ---
        updatable_fields = self._get_self_updatable_fields()

        # --- 2. Security Check: Validate the requested field against the whitelist ---
        if field_label not in updatable_fields:
            return self._format_text_as_html(f"I'm sorry, but you do not have permission to update the '{field_label}' field yourself. Please contact HR for assistance.")
        
        technical_field_name = updatable_fields[field_label]
        
        # --- 3. Get the current user's employee record ---
        employee = self._get_current_employee()
        if not employee:
            return self._format_text_as_html("I couldn't identify your employee record. Please contact support.")

        # --- 4. Perform the write operation ---
        try:
            employee.sudo().write({technical_field_name: new_value})
            _logger.info(f"User {self.env.user.name} successfully updated their {technical_field_name}.")
            return self._format_text_as_html(f"✅ Success! I've updated your '{field_label}' to '{escape(new_value)}'.")
        except Exception as e:
            _logger.error(f"Failed to update info for user {self.env.user.name}: {e}")
            return self._format_text_as_html("❌ I'm sorry, something went wrong and I couldn't save your changes. Please try again later.")
        
    # Add this new function in Section 1
    def _get_employee_self_service_fields(self):
        """
        SECURITY: Returns a whitelist of technical field names that are safe
        for an employee to view on their own record.
        """
        return [
            'parent_id',       # Manager
            'coach_id',        # Coach
            'department_id',   # Department
            'job_title',       # Job Title
            'work_email',      # Work Email
            'work_phone',      # Work Phone
            'mobile_phone',    # Mobile Phone
        ]

    # Replace the entire _handle_employee_request function with this one
    # In your ai_hr_chatbot.py file, replace this entire function
# In your ai_hr_chatbot.py file, replace this entire function
    # In your ai_hr_chatbot.py, replace this entire function
    def _handle_employee_request(self, question, session):
        """
        Handles requests from regular employees using a secure, intent-based approach.
        -- MODIFIED to securely handle self-service attendance analysis --
        """
        ALLOWED_EMPLOYEE_INTENTS = [
            'get_attendance_report',
            'get_leave_balance',
            'get_payslip_info',
            'request_leave',
            'update_info',
            'greeting',
            'get_timesheet_report',
            'get_timesheet',
            'get_employee_data',
            'get_attendance_analysis' ,
            'get_missing_timesheet_report',
            'get_company_policy',
            'get_employment_duration'# <<< ADDED
        ]

        intent_data = self._get_llm_intent_and_fields(question)
        intent = intent_data.get('intent')
        employee_name = intent_data.get('employee_name')
        
        # --- NEW: Get target_employees for analysis queries ---
        target_employees = intent_data.get('target_employees')

        if intent not in ALLOWED_EMPLOYEE_INTENTS:
            return self._format_text_as_html(
                "I'm sorry, I can't help with that request. "
                "You can ask me about your own attendance, manager, job title, leave balance, etc."
            )

        # --- SECURITY CHECK & ROUTER ---
        if intent in ['get_attendance_report', 'get_leave_balance', 'get_payslip_info', 'get_timesheet_report', 'get_timesheet']:
            if employee_name != 'self':
                intent_name = intent.replace('_', ' ').replace('get ', '')
                return self._format_text_as_html(f"I'm sorry, but you can only view your own {intent_name}.")
            
            employee = self._get_current_employee()
            if not employee:
                return self._format_text_as_html("I couldn't identify your employee record to process this request.")

            # Route to the correct handler
            if intent == 'get_attendance_report':
                return self._fetch_and_format_attendance_report(employee, intent_data)
            if intent == 'get_leave_balance':
                balance_text = self._get_leave_balance_as_text(employee, intent_data.get('leave_type_str'))
                return Markup(f"Here is your leave balance:\n{balance_text}".replace('\n', '<br/>'))
            if intent == 'get_payslip_info':
                return self._handle_payslip_query(intent_data)
            if intent == 'get_timesheet_report':
                return self._handle_timesheet_query(question, session, intent_data)
            if intent == 'get_timesheet':
                return self._handle_timesheet(question, session, intent_data)
                
        # <<< NEW LOGIC BLOCK for 'get_attendance_analysis' >>>
        elif intent == 'get_attendance_analysis':
            # SECURITY CHECK: Must be a self-service query.
            if target_employees != 'self':
                return self._format_text_as_html("I'm sorry, but you can only analyze your own attendance records.")
            
            # If the check passes, route to the main analysis handler.
            return self._handle_attendance_analysis_query(intent_data)
            
        elif intent == 'get_employee_data':
            # ... (logic for get_employee_data remains the same)
            target_employee = self.env['hr.employee'].sudo().search([('name', 'ilike', employee_name)])
            if employee_name == 'self':
                target_employee = self._get_current_employee()
            if not target_employee:
                return self._format_text_as_html(f"I'm sorry, I couldn't find an employee named '{escape(employee_name)}'.")
            if len(target_employee) > 1:
                return self._initiate_disambiguation(session, question, target_employee, intent_data)
            return self._execute_single_employee_query(target_employee, question, intent_data)
        
        elif intent == 'get_missing_timesheet_report':
        # SECURITY: Employee can only check their own missing timesheets.
        # The AI is instructed to set 'employee_name' to 'self' for self-queries like "my timesheet".
            if intent_data.get('employee_name') and intent_data.get('employee_name') != 'self':
                return self._format_text_as_html("You can only check your own missing timesheets.")
            
            # To be extra safe, we force the query to be for the current user.
            intent_data['employee_name'] = 'self'
            
            # Route to the main handler which already knows how to process single-employee reports.
            return self._handle_missing_timesheet_report(intent_data)

        elif intent == 'request_leave':
            return self._handle_leave_request(intent_data)
        elif intent == 'get_employment_duration': # <<< ADD THIS BLOCK
            return self._handle_employment_duration_query(intent_data)
        elif intent == 'get_company_policy':
            return self._handle_policy_query()
        elif intent == 'update_info':
            return self._handle_update_info_request(intent_data)
        elif intent == 'greeting':
            return self.handle_greeting()

        return self._format_text_as_html("I understood your request, but I am not yet configured to handle it.")
    
    def _handle_timesheet_query(self, question, session, intent_data):
        print("Inside The _handle_timesheet_query #################################### ")
        """Handles a request for an employee's timesheet."""
        employee_name = intent_data.get('employee_name')
        if not employee_name:
            return self._format_text_as_html("Please specify an employee's name to check their timesheet.")

        found_employees = self._find_employee(employee_name)

        if not found_employees:
            return self._format_text_as_html(f"Sorry, I couldn't find an employee named '{escape(employee_name)}' that you can view.")

        if len(found_employees) > 1:
            return self._initiate_disambiguation(session, question, found_employees, intent_data)
        else:
            return self._generate_timesheet_report(found_employees, intent_data)
        
    def _handle_timesheet(self, question, session, intent_data):
        print("Inside The _handle_timesheet_query #################################### ")
        """Handles a request for an employee's timesheet."""
        employee_name = intent_data.get('employee_name')
        if not employee_name:
            return self._format_text_as_html("Please specify an employee's name to check their timesheet.")

        found_employees = self._find_employee(employee_name)

        if not found_employees:
            return self._format_text_as_html(f"Sorry, I couldn't find an employee named '{escape(employee_name)}' that you can view.")

        if len(found_employees) > 1:
            return self._initiate_disambiguation(session, question, found_employees, intent_data)
        else:
            return self._generate_timesheet(found_employees, intent_data)
        
    def _initiate_disambiguation(self, session, question, records, intent_data, record_type='employee'):
        """Creates the pending context for when multiple records are found."""
        options_list = []
        name_field = 'name' # Default for hr.employee, project.project etc.
        
        response_text = [f"I found {len(records)} matching items. Which one are you referring to?"]
        for i, record in enumerate(records):
            # For employees, add extra context like department or job title
            if record_type == 'employee':
                detail = record.department_id.name or record.job_title or 'N/A'
                option_str = f"{i+1}. {record.name} ({detail})"
            else: # For projects or other types
                option_str = f"{i+1}. {getattr(record, name_field)}"
                
            response_text.append(option_str)
            options_list.append({'id': record.id, 'name': getattr(record, name_field)})
        
        context_to_save = {
            'original_question': question,
            'intent_data': intent_data,
            'options': options_list,
        }
        session.write({'pending_context': json.dumps(context_to_save)})
        return Markup("<br/>".join(response_text))
    
    
    # In your AIHRChatbot class, replace this entire function
    def _handle_project_query(self, question, session, intent_data):
        """Handles queries about projects, with expanded analytical capabilities."""
        project_name = intent_data.get('project_name')
        employee_name = intent_data.get('employee_name')
        chosen_project_id = intent_data.get('chosen_project_id')
        query_type = intent_data.get('query_type', 'summary') # Default to summary

        # --- Path 1: A specific project has been chosen after disambiguation ---
        if chosen_project_id:
            project = self.env['project.project'].sudo().browse(chosen_project_id)
            return self._generate_project_details_response(project, query_type)

        # --- Path 2: Search by project name ---
        if project_name:
            all_projects_matched = self.env['project.project'].sudo().search([('name', 'ilike', project_name)])
            if not all_projects_matched:
                return self._format_text_as_html(f"Sorry, I couldn't find any project named '{escape(project_name)}'.")

            # Simple security for now: allow if project exists. A better check could be based on followers.
            # (Your existing security check is also good, this is just a placeholder)
            accessible_projects = all_projects_matched

            if not accessible_projects:
                return self._format_text_as_html(f"I found a project named '{escape(project_name)}', but you do not have permission to view its details.")
            
            if len(accessible_projects) > 1:
                return self._initiate_disambiguation(session, question, accessible_projects, intent_data, 'project')
            else:
                return self._generate_project_details_response(accessible_projects, query_type)

        # --- Path 3: Search for projects by employee ---
        elif employee_name:
            # Re-using the disambiguation logic for employees is a good pattern
            employee_matches = self._find_employee(employee_name)
            if not employee_matches:
                 return self._format_text_as_html(f"I couldn't find an employee named '{escape(employee_name)}' that you can view.")
            if len(employee_matches) > 1:
                return self._initiate_disambiguation(session, question, employee_matches, intent_data)
            
            employee = employee_matches
            timesheets = self.env['account.analytic.line'].sudo().search([('employee_id', '=', employee.id)])
            projects = timesheets.mapped('project_id')

            if not projects:
                return self._format_text_as_html(f"I could not find any projects that **{escape(employee.name)}** has logged time on.")

            project_list = [f"<li>{escape(p.name)}</li>" for p in projects]
            response_html = f"<p>Here are the projects that **{escape(employee.name)}** has worked on:</p><ul>{''.join(project_list)}</ul>"
            return Markup(response_html)

        else:
            return self._format_text_as_html("I'm not sure how to look for the project. Please specify a project name or an employee.")

    # In your AIHRChatbot class, replace this entire function
    def _generate_project_details_response(self, project, query_type='summary'):
        """
        Formats details of a single project based on the query type (summary, team, financials).
        """
        if query_type == 'team_composition':
            timesheets = self.env['account.analytic.line'].sudo().search([('project_id', '=', project.id)])
            team_members = timesheets.mapped('employee_id')
            if not team_members:
                return self._format_text_as_html(f"I couldn't find any employees who have logged time on the **{escape(project.name)}** project.")
            
            member_list = [f"<li>{escape(member.name)} ({escape(member.job_title or 'N/A')})</li>" for member in team_members]
            return Markup(f"<p>The following team members have logged time on **{escape(project.name)}**:</p><ul>{''.join(member_list)}</ul>")

        elif query_type == 'financials':
            # NOTE: This requires the project to have cost/revenue data configured in Odoo.
            # These fields may not exist in a standard Odoo install without customization or specific modules.
            # I'm using standard fields where possible (planned_hours, total_timesheet_time).
            total_hours_logged = project.total_timesheet_time
            planned_hours = project.planned_hours
            
            # Simple progress metric
            progress = (total_hours_logged / planned_hours * 100) if planned_hours > 0 else 0
            
            response_parts = [
                f"Here is a financial and effort summary for **{escape(project.name)}**:",
                f"- <b>Total Hours Logged:</b> {total_hours_logged:.2f} hours",
                f"- <b>Planned Hours:</b> {planned_hours:.2f} hours",
                f"- <b>Progress (based on hours):</b> {progress:.1f}%",
                f"- <b>Project Manager:</b> {escape(project.user_id.name or 'N/A')}",
                f"- <b>Customer:</b> {escape(project.partner_id.name or 'Internal')}"
            ]
            return Markup("<br/>".join(response_parts))

        else: # Default to 'summary'
            response_parts = [
                f"Here are the details for the project **{escape(project.name)}**:",
                f"- **Project Manager:** {escape(project.user_id.name or 'Not Assigned')}",
                f"- **Customer:** {escape(project.partner_id.name or 'Internal Project')}",
                f"- **Status:** {escape(project.stage_id.name or 'N/A')}",
                f"- **Start Date:** {project.date_start.strftime('%B %d, %Y') if project.date_start else 'N/A'}",
                f"- **End Date:** {project.date.strftime('%B %d, %Y') if project.date else 'N/A'}",
            ]
            return Markup("<br/>".join(response_parts))


    # Replace your entire _generate_timesheet_report function with this new one
    def _generate_timesheet(self, employee, intent_data):
        """Queries and formats timesheet data into a professionally styled HTML table."""
        date_range_str = intent_data.get('date_range_str', 'this month')
        start_date, end_date = self._parse_date_range(date_range_str)

        if not start_date:
            return self._format_text_as_html("I'm sorry, I didn't understand that date range.")
        
        timesheets = self.env['account.analytic.line'].sudo().search([
            ('employee_id', '=', employee.id),
            ('date', '>=', start_date),
            ('date', '<=', end_date),
        ], order='date desc')

        if not timesheets:
            return self._format_text_as_html(f"I couldn't find any timesheet entries for **{escape(employee.name)}** for {escape(date_range_str)}.")

        # --- NEW: Professional CSS Styles ---
        table_style = "width: 100%; border-collapse: collapse; font-family: sans-serif; font-size: 14px;"
        header_style = "background-color: #6a6a6a; color: white; padding: 10px; text-align: left; border: 1px solid #ddd;"
        cell_style = "padding: 10px; border: 1px solid #ddd; vertical-align: top;"
        hours_cell_style = f"{cell_style} text-align: right;"
        total_row_style = "font-weight: bold; border-top: 2px solid #555;"
        
        html_table = [
            f"<p>Here is the timesheet for **{escape(employee.name)}** for {escape(date_range_str)}:</p>",
            f"<table style='{table_style}'>",
            "<thead><tr>"
            f"<th style='{header_style} width: 15%;'>Date</th>"
            f"<th style='{header_style} width: 20%;'>Project</th>"
            f"<th style='{header_style} width: 20%;'>Task</th>"
            f"<th style='{header_style} width: 35%;'>Description</th>"
            f"<th style='{header_style} width: 10%; text-align: right;'>Hours</th>"
            "</tr></thead>",
            "<tbody>"
        ]
        
        total_hours = 0.0
        for i, line in enumerate(timesheets):
            total_hours += line.unit_amount
            # Add zebra striping (alternating row colors) for better readability
            row_style = "background-color: #f8f8f8;" if i % 2 == 0 else "background-color: #ffffff;"
            
            html_table.append(
                f"<tr style='{row_style}'>"
                f"<td style='{cell_style}'>{line.date.strftime('%Y-%m-%d')}</td>"
                f"<td style='{cell_style}'>{escape(line.project_id.name or 'N/A')}</td>"
                f"<td style='{cell_style}'>{escape(line.task_id.name or 'N/A')}</td>"
                f"<td style='{cell_style}'>{escape(line.name or '')}</td>"
                f"<td style='{hours_cell_style}'>{line.unit_amount:.2f}</td>"
                f"</tr>"
            )
        
        # Final row for the total
        html_table.append(
            f"<tr>"
            f"<td colspan='4' style='{cell_style} {total_row_style} text-align: right;'><strong>Total</strong></td>"
            f"<td style='{hours_cell_style} {total_row_style}'><strong>{total_hours:.2f}</strong></td>"
            f"</tr>"
        )
        
        html_table.append("</tbody></table>")
        return Markup("".join(html_table))
    



    def _generate_timesheet_report(self, employee, intent_data):
        """
        Queries and formats a detailed, analytical timesheet report with project summaries
        and analysis of missing entries.
        """
        date_range_str = intent_data.get('date_range_str', 'this month')
        start_date, end_date = self._parse_date_range(date_range_str)

        if not start_date:
            return self._format_text_as_html("I'm sorry, I didn't understand that date range.")
        
        timesheets = self.env['account.analytic.line'].sudo().search([
            ('employee_id', '=', employee.id),
            ('date', '>=', start_date),
            ('date', '<=', end_date),
        ], order='project_id, date asc')

        if not timesheets:
            return self._format_text_as_html(f"I couldn't find any timesheet entries for **{escape(employee.name)}** for {escape(date_range_str)}.")

        # --- 1. Process and Aggregate Data ---
        project_summary = defaultdict(float)
        project_lines = defaultdict(list)
        dates_with_entries = set()
        grand_total_hours = 0.0

        for line in timesheets:
            project_name = line.project_id.name or "Internal Tasks / Not Specified"
            project_summary[project_name] += line.unit_amount
            project_lines[project_name].append(line)
            dates_with_entries.add(line.date)
            grand_total_hours += line.unit_amount

        # --- 2. Analyze for Missing Timesheets ---
        expected_days = self._get_expected_working_dates(employee, start_date, end_date)
        missing_days = sorted(list(expected_days - dates_with_entries))

        # --- 3. Build the HTML Response ---
        html = [f"<h2>Timesheet Analysis for {escape(employee.name)}</h2>"]
        html.append(f"<p><b>Period:</b> {start_date.strftime('%B %d, %Y')} to {end_date.strftime('%B %d, %Y')}</p>")

        # Section: Project Summary
        html.append("<h3>📊 Project Summary</h3>")
        html.append("<table class='o_list_view table table-condensed table-striped'><thead><tr><th>Project</th><th class='text-right'>Total Hours</th></tr></thead><tbody>")
        for project, total_hours in sorted(project_summary.items()):
            html.append(f"<tr><td>{escape(project)}</td><td class='text-right'>{total_hours:.2f}</td></tr>")
        html.append(f"<tr style='font-weight:bold; border-top: 2px solid black;'><td><strong>Grand Total</strong></td><td class='text-right'><strong>{grand_total_hours:.2f}</strong></td></tr>")
        html.append("</tbody></table>")

        # Section: Detailed Log
        html.append("<h3 style='margin-top: 20px;'>📄 Detailed Log</h3>")
        for project, lines in sorted(project_lines.items()):
            html.append(f"<h4 style='margin-top: 15px; font-style: italic;'>Project: {escape(project)}</h4>")
            html.append("<table class='o_list_view table table-sm'><thead><tr><th style='width:15%;'>Date</th><th>Description</th><th class='text-right' style='width:10%;'>Hours</th></tr></thead><tbody>")
            for line in lines:
                html.append(f"<tr><td>{line.date.strftime('%Y-%m-%d')}</td><td>{escape(line.name or 'No description')}</td><td class='text-right'>{line.unit_amount:.2f}</td></tr>")
            html.append("</tbody></table>")

        # Section: Missing Timesheets
        if missing_days:
            html.append("<h3 style='margin-top: 20px;'>⚠️ Dates with Missing Timesheets</h3>")
            html.append("<p>The following are scheduled workdays within the period where no timesheet entries were found:</p>")
            dates_str = ", ".join([d.strftime('%b %d') for d in missing_days])
            html.append(f"<p style='background-color: #fff8e1; border-left: 4px solid #ffc107; padding: 10px;'><b>{dates_str}</b></p>")

        return Markup("".join(html))
    
    
    
    def _parse_date_range(self, date_range_str):
        """
        Parses common string phrases and specific dates into start and end dates.
        -- MODIFIED to handle month-year formats without a space, like "August2025" --
        """
        today = date.today()
        start_date, end_date = None, None
        
        if not date_range_str:
            date_range_str = 'this month'
        date_range_str = date_range_str.lower().strip()

        # --- Logic for relative date phrases ---
        if date_range_str == 'today':
            start_date = end_date = today
        elif date_range_str == 'yesterday':
            start_date = end_date = today - timedelta(days=1)
        elif date_range_str == 'this week':
            start_date = today - timedelta(days=today.weekday())
            end_date = start_date + timedelta(days=6)
        
        elif date_range_str == 'last week':
            end_date = today - timedelta(days=today.weekday() + 1)
            start_date = end_date - timedelta(days=6)
        elif date_range_str == 'this month':
            start_date = today.replace(day=1)
            end_date = (start_date + timedelta(days=32)).replace(day=1) - timedelta(days=1)
        elif date_range_str == 'last month':
            first_day_current_month = today.replace(day=1)
            end_date = first_day_current_month - timedelta(days=1)
            start_date = end_date.replace(day=1)
            # --- ADD THE NEW BLOCK HERE ---
        elif date_range_str == 'last year':
            last_year = today.year - 1
            start_date = date(last_year, 1, 1)
            end_date = date(last_year, 12, 31)

        # --- Logic to handle specific date formats ---
        else:
            try:
                parsed_date = datetime.strptime(date_range_str, '%Y-%m-%d').date()
                start_date = end_date = parsed_date
            except ValueError:
                try:
                    parsed_date = datetime.strptime(date_range_str, '%d-%m-%Y').date()
                    start_date = end_date = parsed_date
                except ValueError:
                    try:
                        # --- NEW: Use regex to find month and year even without a space ---
                        # This pattern looks for a month name followed by a 4-digit year
                        month_names = '|'.join(calendar.month_name[1:]).lower()
                        match = re.match(f'({month_names})(\d{{4}})', date_range_str)
                        
                        if match:
                            month_name = match.group(1)
                            year = int(match.group(2))
                        else:
                            # Fallback to the original split method for "Month YYYY" with a space
                            parts = date_range_str.split()
                            month_name = parts[0]
                            year = int(parts[1])
                        # --- END NEW LOGIC ---

                        month = list(calendar.month_name).index(month_name.capitalize())
                        start_date = date(year, month, 1)
                        end_date = date(year, month, calendar.monthrange(year, month)[1])
                    except (ValueError, IndexError):
                        return None, None
        
        return start_date, end_date
        

        # Add this new function in Section 3
    # In your ai_hr_chatbot.py, replace this function
    def _handle_job_title_query(self, session, intent_data):
        """
        Handles queries for employees by job title.
        -- MODIFIED to accept session and save its context for follow-ups --
        """
        job_title = intent_data.get('job_title')
        report_format = intent_data.get('report_format', 'list')

        if not job_title:
            return self._format_text_as_html("Please specify a job title.")

        viewable_employees = self._get_viewable_employees()
        matched_employees = viewable_employees.filtered(
            lambda emp: emp.job_title and job_title.lower() in emp.job_title.lower()
        )

        if not matched_employees:
            return self._format_text_as_html(f"I could not find any employees with a job title like '{escape(job_title)}'.")

        # <<< ADDED: Save the context of this query for potential follow-ups >>>
        session.write({'last_query_context': json.dumps(intent_data)})
        
        if report_format == 'count':
            count = len(matched_employees)
            return self._format_text_as_html(f"There are **{count}** employees with a job title like '{escape(job_title)}'.")
        else: # Default to 'list'
            html_parts = [f"<p>Here is the list of employees with a job title like '{escape(job_title)}':</p>"]
            html_parts.append("<ul style='list-style-type: disc; margin-left: 20px;'>")
            for emp in matched_employees.sorted('name'):
                html_parts.append(f"<li>{escape(emp.name)} ({escape(emp.job_title)})</li>")
            html_parts.append("</ul>")
            return Markup("".join(html_parts))


    def _handle_payslip_query(self, intent_data):
        """
        Securely handles a request from a user to get their own payslip information.
        This function ONLY works for the currently logged-in user.
        """
        date_range_str = intent_data.get('date_range_str')

        # --- 1. SECURITY: Get the current employee. This feature is self-service ONLY. ---
        employee = self._get_current_employee()
        if not employee:
            return self._format_text_as_html("I couldn't identify your employee record to fetch a payslip.")

        # --- 2. Calculate the date range ---
        today = date.today()
        start_date = None
        end_date = None

        if date_range_str == 'last month':
            first_day_current_month = today.replace(day=1)
            last_day_last_month = first_day_current_month - timedelta(days=1)
            start_date = last_day_last_month.replace(day=1)
            end_date = last_day_last_month
        else:
            # Simple parsing for "Month YYYY" format
            try:
                # Assumes format like "July 2025"
                month_name, year_str = date_range_str.split()
                month = list(calendar.month_name).index(month_name.capitalize())
                year = int(year_str)
                start_date = date(year, month, 1)
                end_date = date(year, month, calendar.monthrange(year, month)[1])
            except (ValueError, IndexError):
                return self._format_text_as_html("I'm sorry, I didn't understand that date. Please ask for 'last month' or use a format like 'July 2025'.")

        # --- 3. Query Odoo for the payslip ---
        payslip = self.env['hr.payslip'].sudo().search([
            ('employee_id', '=', employee.id),
            ('date_from', '>=', start_date),
            ('date_to', '<=', end_date),
            ('state', 'in', ['done', 'paid']), # Only show confirmed payslips
        ], limit=1)

        if not payslip:
            return self._format_text_as_html(f"I couldn't find a payslip for you for {date_range_str}.")

        # --- 4. Extract Data and Build Response ---
        # Find the Net Wage line. 'NET' is the standard code in most Odoo localizations.
        net_line = payslip.line_ids.filtered(lambda line: line.code == 'NET')
        net_salary_str = "not found"
        if net_line:
            # Format the salary with currency
            currency = self.env.company.currency_id
            net_salary_str = f"{currency.symbol} {net_line.total:,.2f}"

        # Build a secure download link for the PDF report
        # The XML ID for the standard payslip report is 'hr_payroll.action_report_payslip'
        report_url = f"/report/pdf/hr_payroll.action_report_payslip/{payslip.id}"

        response_parts = [
            f"Here are the details for your payslip from **{payslip.date_from.strftime('%B %Y')}**:",
            f"- **Net Salary:** {net_salary_str}",
            f"- **Payslip Reference:** {payslip.number}",
            f"You can view the full details here: <a href='{report_url}' target='_blank'>**Download PDF**</a>"
        ]
        
        return Markup("<br/>".join(response_parts))
    
    # Add this new function in Section 3
    def _handle_leave_request(self, intent_data):
        """Handles a request from a user to apply for time off."""
        leave_type_str = intent_data.get('leave_type_str')
        start_date_str = intent_data.get('start_date')
        end_date_str = intent_data.get('end_date')

        if not all([leave_type_str, start_date_str, end_date_str]):
            return self._format_text_as_html("I'm missing some information. To apply for leave, I need the type of leave, a start date, and an end date.")

        # --- 1. SECURITY: Get the current employee. This is self-service ONLY. ---
        employee = self._get_current_employee()
        if not employee:
            return self._format_text_as_html("I couldn't identify your employee record to submit a leave request.")

        # --- 2. Find the corresponding Leave Type record in Odoo ---
        leave_type = self.env['hr.leave.type'].search([('name', 'ilike', leave_type_str)], limit=1)
        print("leave type iss===>",leave_type)
        if not leave_type:
            return self._format_text_as_html(f"I'm sorry, I couldn't find a leave type named '{escape(leave_type_str)}'. Please use an official leave type.")

        # --- 3. Parse dates and perform validation ---
        try:
            start_date = datetime.strptime(start_date_str, '%Y-%m-%d').date()
            end_date = datetime.strptime(end_date_str, '%Y-%m-%d').date()
            if start_date > end_date:
                return self._format_text_as_html("The start date of your leave cannot be after the end date.")
        except ValueError:
            return self._format_text_as_html("I had trouble understanding the dates. The AI should provide dates in YYYY-MM-DD format.")

        # --- 4. Create the Leave Request record in Odoo ---
        print("hellloo=>>>>>")
        try:
            leave_request_values = {
                'name': f"Time Off request via Chatbot: {leave_type_str}",
                'employee_id': employee.id,
                'holiday_status_id': leave_type.id,
                'request_date_from': start_date,
                'request_date_to': end_date,
                'holiday_type': 'employee',
            }
            leave_request = self.env['hr.leave'].sudo().create(leave_request_values)
            _logger.info(f"Successfully created leave request {leave_request.id} for {employee.name}.")
            
            # --- 5. Return a success message ---
            return self._format_text_as_html(
                f"✅ Your request for **{leave_type.name}** from **{start_date.strftime('%B %d, %Y')}** to **{end_date.strftime('%B %d, %Y')}** has been submitted for approval."
            )
        except Exception as e:
            print(f"Failed to create leave request for {employee.name}: {e}")
            return self._format_text_as_html("❌ I'm sorry, an unexpected error occurred while trying to submit your leave request. This could be due to insufficient leave balance or other validation rules.")


        # Add this new function in Section 3
    def _handle_visual_report_query(self, question, session, intent_data):
        """Handles requests that require generating a visual chart."""
        report_type = intent_data.get('report_type')

        if report_type == 'leave_balance_chart':
            # --- 1. Get Manager and Team Data ---
            manager = self._get_current_employee()
            if not manager or not manager.child_ids:
                return self._format_text_as_html("I can't generate a team chart because you do not appear to be a manager with direct reports.")
            
            team_members = manager.child_ids
            
            # --- 2. Collect Leave Balance Data ---
            # Structure: {'Employee Name': {'Leave Type': Balance}}
            chart_data = {}
            all_leave_types = set()
            for member in team_members:
                balances = self._get_leave_balance_as_text(member)
                if balances == "No leave allocations found.":
                    continue
                
                chart_data[member.name] = {}
                for line in balances.split('\n'):
                    parts = line.split(':')
                    if len(parts) == 2:
                        leave_type = parts[0].strip().lstrip('- ')
                        balance_str = parts[1].strip().split()[0]
                        try:
                            balance = float(balance_str)
                            chart_data[member.name][leave_type] = balance
                            all_leave_types.add(leave_type)
                        except ValueError:
                            continue
            
            if not chart_data:
                return self._format_text_as_html("I couldn't find any leave balance data for your team to create a chart.")

            # --- 3. Generate the Bar Chart using Matplotlib ---
            sorted_leave_types = sorted(list(all_leave_types))
            employee_names = list(chart_data.keys())
            x = np.arange(len(employee_names)) # the label locations
            width = 0.8 / len(sorted_leave_types) # the width of the bars
            multiplier = 0

            fig, ax = plt.subplots(figsize=(10, 6), layout='constrained')

            for leave_type in sorted_leave_types:
                offset = width * multiplier
                balances = [chart_data[name].get(leave_type, 0) for name in employee_names]
                rects = ax.bar(x + offset, balances, width, label=leave_type)
                ax.bar_label(rects, padding=3, fmt='%.1f')
                multiplier += 1

            ax.set_ylabel('Remaining Days')
            ax.set_title('Remaining Leave Balances for Your Team')
            ax.set_xticks(x + width, employee_names, rotation=25, ha='right')
            ax.legend(loc='upper right', ncols=1)
            ax.set_ylim(0, max([max(d.values()) for d in chart_data.values()]) * 1.2 + 2) # Add some padding

            # --- 4. Save Chart to an In-Memory Buffer ---
            buf = io.BytesIO()
            plt.savefig(buf, format='png', dpi=100)
            buf.seek(0)
            image_base64 = base64.b64encode(buf.read())
            buf.close()
            plt.close(fig) # Close the figure to free up memory

            # --- 5. Create an Odoo Attachment ---
            attachment = self.env['ir.attachment'].sudo().create({
                'name': f'leave_balance_chart_{session.id}.png',
                'datas': image_base64,
                'res_model': 'ai.hr.chatbot.session',
                'res_id': session.id,
            })

            # --- 6. Build the HTML Response with the Image ---
            img_url = f'/web/image/{attachment.id}'
                    # Use the attachment's name as the default download filename
            download_filename = attachment.name

            response_html = f"""
            <p>Here is the chart of remaining leave balances for your team:</p>
            <img src='{img_url}' alt='Leave Balance Chart' style='max-width:100%; height:auto;'/>
            <p style='margin-top: 10px;'>
                <a href='{img_url}' download='{download_filename}' target='_blank' 
                style='text-decoration: none; padding: 8px 12px; font-size: 14px; color: white; background-color: #714B67; border-radius: 5px;'>
                    ⬇️ Download Chart
                </a>
            </p>
            """
            return Markup(response_html)

        else:
            return self._format_text_as_html("I'm sorry, I don't know how to create that type of chart yet.")
        
    # Add this new function in Section 5
    # In Section 5, replace the old function with this new one.
   # In Section 5, replace the entire function with this one.

    def _fetch_and_format_attendance_report(self, employee, intent_data):
        """
        Fetches attendance records for a given employee and date range,
        then formats them into a clean HTML list.
        -- REFACTORED to use the central _parse_date_range helper --
        """
        date_str = intent_data.get('date_str', 'today')
        user_tz = timezone(self.env.user.tz or 'UTC')

        # --- 1. Use the powerful, centralized date parsing function ---
        start_date, end_date = self._parse_date_range(date_str)

        # --- 2. Handle parsing failure ---
        if not start_date:
            # This now handles all invalid date formats gracefully
            return self._format_text_as_html(
                f"I'm sorry, I couldn't understand the date reference '{escape(date_str)}'. "
                f"Please try 'today', 'yesterday', 'last month', or a date like 'YYYY-MM-DD'."
            )

        # --- 3. Create a user-friendly period string for the response title ---
        if start_date == end_date:
            period_str = f"for {start_date.strftime('%B %d, %Y')}"
        else:
            period_str = f"from {start_date.strftime('%B %d')} to {end_date.strftime('%B %d, %Y')}"

        # --- 4. Query Odoo for attendance records (this part remains the same) ---
        start_datetime_utc = datetime.combine(start_date, datetime.min.time()).astimezone(user_tz).astimezone(timezone('UTC'))
        end_datetime_utc = datetime.combine(end_date, datetime.max.time()).astimezone(user_tz).astimezone(timezone('UTC'))
        
        attendances = self.env['hr.attendance'].sudo().search([
            ('employee_id', '=', employee.id),
            ('check_in', '>=', start_datetime_utc),
            ('check_in', '<=', end_datetime_utc),
        ], order='check_in asc')

        if not attendances:
            return self._format_text_as_html(f"I couldn't find any attendance records for **{employee.name}** {period_str}.")

        # --- 5. Build the HTML response (this part remains the same) ---
        html_parts = [f"<p>Here is the attendance summary for <strong>{employee.name}</strong> {period_str}:</p>"]
        html_parts.append("<ul style='list-style-type: none; padding-left: 0; line-height: 1.6;'>")
        for att in attendances:
            check_in_local = att.check_in.astimezone(user_tz)
            check_out_str = "Still logged in"
            worked_hours_str = ""
            if att.check_out:
                check_out_local = att.check_out.astimezone(user_tz)
                check_out_str = f"Check-out: {check_out_local.strftime('%I:%M %p')}"
                worked_hours_str = f"&nbsp;&nbsp;<i>(Total: {att.worked_hours:.2f} hrs)</i>"

            html_parts.append(
                f"<li style='margin-bottom: 8px;'>"
                f"📅 <strong>{check_in_local.strftime('%A, %b %d')}</strong><br/>"
                f"&nbsp;&nbsp;&nbsp;➡️ Check-in: {check_in_local.strftime('%I:%M %p')}<br/>"
                f"&nbsp;&nbsp;&nbsp;⬅️ {check_out_str}{worked_hours_str}"
                f"</li>"
            )
        html_parts.append("</ul>")

        return Markup("".join(html_parts))
    # Add this new function in Section 3
    # In Section 3, replace the existing function with this one.
    def _handle_attendance_query(self, question, session, intent_data):
        """
        Handles attendance requests with improved access control.
        It now distinguishes between "not found" and "access denied".
        """
        employee_name = intent_data.get('employee_name')
        if not employee_name or employee_name == 'self':
            employee = self._get_current_employee()
            if not employee:
                return self._format_text_as_html("I couldn't identify your employee record.")
            return self._fetch_and_format_attendance_report(employee, intent_data)

        # 1. Search the entire company to see if the employee exists.
        all_employees_with_name = self.env['hr.employee'].sudo().search([('name', 'ilike', employee_name)])

        if not all_employees_with_name:
            return self._format_text_as_html(f"Sorry, I couldn't find an employee in the company named '{escape(employee_name)}'.")

        # 2. Check if any of the found employees are accessible to the current user.
        viewable_employees = self._get_viewable_employees()
        accessible_matches = all_employees_with_name.filtered(lambda emp: emp in viewable_employees)

        # 3. If no matches are accessible, return an access denied error.
        if not accessible_matches:
            return self._format_text_as_html(f"You do not have permission to view the attendance for '{escape(employee_name)}'. They may not be in your team.")

        # 4. If accessible, proceed with disambiguation or fetching the report.
        if len(accessible_matches) > 1:
            options_list = []
            response_text = [f"I found {len(accessible_matches)} employees matching '{escape(employee_name)}' in your team. Which one?"]
            for i, emp in enumerate(accessible_matches):
                option_str = f"{i+1}. {emp.name} ({emp.department_id.name or emp.job_title or 'N/A'})"
                response_text.append(option_str)
                options_list.append({'id': emp.id, 'name': emp.name})
            
            context_to_save = {'original_question': question, 'intent_data': intent_data, 'options': options_list}
            session.write({'pending_context': json.dumps(context_to_save)})
            return Markup("<br/>".join(response_text))
        else:
            # Exactly one accessible match found
            return self._fetch_and_format_attendance_report(accessible_matches, intent_data)
        

    # In your ai_hr_chatbot.py, replace this entire function
    def _handle_leave_balance_query(self, question, session, intent_data):
        """
        Handles leave balance requests with improved access control and filtering.
        """
        employee_name = intent_data.get('employee_name')
        leave_type_str = intent_data.get('leave_type_str') # <<< Get the specific leave type

        # --- Self-service logic ---
        if not employee_name or employee_name == 'self':
            employee = self._get_current_employee()
            if not employee:
                return self._format_text_as_html("I couldn't identify your employee record.")
            
            # Pass the specific leave type to the data function
            balance_text = self._get_leave_balance_as_text(employee, leave_type_str=leave_type_str)
            
            # Customize the response header
            header = f"Here is the leave balance for **{employee.name}**:"
            if leave_type_str:
                header = f"Here is the **{leave_type_str}** balance for **{employee.name}**:"
                
            response = f"{header}\n{balance_text}"
            return Markup(response.replace('\n', '<br/>'))

        # --- Logic for querying others (managers/admins) ---
        all_employees_with_name = self.env['hr.employee'].sudo().search([('name', 'ilike', employee_name)])
        if not all_employees_with_name:
            return self._format_text_as_html(f"Sorry, I couldn't find an employee named '{escape(employee_name)}'.")

        viewable_employees = self._get_viewable_employees()
        accessible_matches = all_employees_with_name.filtered(lambda emp: emp in viewable_employees)

        if not accessible_matches:
            return self._format_text_as_html(f"You do not have permission to view the leave balance for '{escape(employee_name)}'.")

        if len(accessible_matches) > 1:
            return self._initiate_disambiguation(session, question, accessible_matches, intent_data)
        else:
            employee = accessible_matches
            balance_text = self._get_leave_balance_as_text(employee, leave_type_str=leave_type_str)
            
            header = f"Here is the leave balance for **{employee.name}**:"
            if leave_type_str:
                header = f"Here is the **{leave_type_str}** balance for **{employee.name}**:"

            response = f"{header}\n{balance_text}"
            return Markup(response.replace('\n', '<br/>'))
            
        # Add this new function in Section 3
    # In Section 3, replace the old _handle_leave_balance_query with this one
    # In Section 3, replace the existing function with this one.
    # def _handle_leave_balance_query(self, question, session, intent_data):
    #     """
    #     Handles leave balance requests with improved access control.
    #     """
    #     employee_name = intent_data.get('employee_name')
    #     if not employee_name or employee_name == 'self':
    #         employee = self._get_current_employee()
    #         if not employee:
    #             return self._format_text_as_html("I couldn't identify your employee record.")
    #         balance_text = self._get_leave_balance_as_text(employee)
    #         response = f"Here is the leave balance for **{employee.name}**:\n{balance_text}"
    #         return Markup(response.replace('\n', '<br/>'))

    #     # 1. Search the entire company.
    #     all_employees_with_name = self.env['hr.employee'].sudo().search([('name', 'ilike', employee_name)])

    #     if not all_employees_with_name:
    #         return self._format_text_as_html(f"Sorry, I couldn't find an employee in the company named '{escape(employee_name)}'.")

    #     # 2. Check for access permissions.
    #     viewable_employees = self._get_viewable_employees()
    #     accessible_matches = all_employees_with_name.filtered(lambda emp: emp in viewable_employees)

    #     if not accessible_matches:
    #         return self._format_text_as_html(f"You do not have permission to view the leave balance for '{escape(employee_name)}'. They may not be in your team.")

    #     # 3. Proceed with original logic on the accessible results.
    #     if len(accessible_matches) > 1:
    #         options_list = []
    #         response_text = [f"I found {len(accessible_matches)} employees matching '{escape(employee_name)}' in your team. Which one?"]
    #         for i, emp in enumerate(accessible_matches):
    #             option_str = f"{i+1}. {emp.name} ({emp.department_id.name or emp.job_title or 'N/A'})"
    #             response_text.append(option_str)
    #             options_list.append({'id': emp.id, 'name': emp.name})

    #         context_to_save = {'original_question': question, 'intent_data': intent_data, 'options': options_list}
    #         session.write({'pending_context': json.dumps(context_to_save)})
    #         return Markup("<br/>".join(response_text))
    #     else:
    #         employee = accessible_matches
    #         balance_text = self._get_leave_balance_as_text(employee)
    #         response = f"Here is the leave balance for **{employee.name}**:\n{balance_text}"
    #         return Markup(response.replace('\n', '<br/>'))
        
    # Add this new function to your AIHRChatbot class
    # Replace your entire _get_expected_working_dates function with this corrected version
    
    # --- NEW: Add this entire function to Section 3 ---
    def _handle_attendance_analysis_query(self, intent_data):
        """Handles complex analytical queries about attendance like lateness, overtime, etc."""
        analysis_type = intent_data.get('analysis_type')
        date_range_str = intent_data.get('date_range_str', 'this week')
        target = intent_data.get('target_employees', 'team')

        manager = self._get_current_employee()
        if not manager:
            return self._format_text_as_html("I can't identify your employee record.")

        # Determine the set of employees to analyze
        if target == 'team':
            if not manager.child_ids:
                return self._format_text_as_html("You don't appear to have any direct reports to analyze.")
            employees_to_check = manager.child_ids
        elif target == 'self':
            employees_to_check = manager
        else: # A specific employee name was given
            # Use the existing _find_employee logic which respects permissions
            found_employee = self._find_employee(target)
            if not found_employee:
                return self._format_text_as_html(f"I couldn't find an employee named '{escape(target)}' that you can view.")
            if len(found_employee) > 1:
                return self._format_text_as_html(f"I found multiple employees named '{escape(target)}'. Please be more specific.")
            employees_to_check = found_employee
        
        start_date, end_date = self._parse_date_range(date_range_str)
        if not start_date:
            return self._format_text_as_html(f"I couldn't understand the date range '{escape(date_range_str)}'.")

        # --- Router to specific analysis logic ---
        if analysis_type == 'lateness':
            return self._analyze_lateness(employees_to_check, start_date, end_date)
        elif analysis_type == 'overtime':
            return self._analyze_overtime(employees_to_check, start_date, end_date)
        elif analysis_type == 'absenteeism':
            return self._analyze_absenteeism(employees_to_check, start_date, end_date)
        else:
            return self._format_text_as_html(f"I don't know how to perform a '{analysis_type}' analysis yet.")

    def _analyze_lateness(self, employees, start_date, end_date):
        """Identifies attendance records where the check-in is after the scheduled start time."""
        user_tz = timezone(self.env.user.tz or 'UTC')
        late_records = []

        for emp in employees:
            if not emp.resource_calendar_id: continue
            
            # Find the earliest start time for any given workday for this employee
            calendar = emp.resource_calendar_id
            work_intervals = calendar.attendance_ids
            if not work_intervals: continue
            
            # Simple approach: assume the earliest start time in their calendar is the official start time
            # A more robust solution might check the specific day of the week.
            expected_start_hour = min(work_intervals.mapped('hour_from'))

            attendances = self.env['hr.attendance'].sudo().search([
                ('employee_id', '=', emp.id),
                ('check_in', '>=', datetime.combine(start_date, datetime.min.time())),
                ('check_in', '<=', datetime.combine(end_date, datetime.max.time())),
            ], order='check_in asc')

            for att in attendances:
                check_in_local = att.check_in.astimezone(user_tz)
                check_in_time_float = check_in_local.hour + check_in_local.minute / 60.0
                
                # Check if it's a working day for them before flagging as late
                if str(check_in_local.weekday()) in work_intervals.mapped('dayofweek'):
                    if check_in_time_float > expected_start_hour:
                        late_by_minutes = (check_in_time_float - expected_start_hour) * 60
                        late_records.append({
                            'name': emp.name,
                            'date': check_in_local.strftime('%Y-%m-%d (%A)'),
                            'check_in': check_in_local.strftime('%I:%M %p'),
                            'late_by': f"{int(late_by_minutes)} mins"
                        })

        if not late_records:
            return self._format_text_as_html(f"I found no late check-ins for the selected employees between {start_date.strftime('%b %d')} and {end_date.strftime('%b %d')}.")

        # Build HTML Table
        html = [f"<h3>Lateness Report ({start_date.strftime('%b %d')} to {end_date.strftime('%b %d')})</h3>"]
        html.append("<table class='o_list_view table table-condensed table-striped'><thead><tr><th>Employee</th><th>Date</th><th>Check-in Time</th><th>Late By</th></tr></thead><tbody>")
        for rec in sorted(late_records, key=lambda x: (x['date'], x['name'])):
            html.append(f"<tr><td>{escape(rec['name'])}</td><td>{rec['date']}</td><td>{rec['check_in']}</td><td>{rec['late_by']}</td></tr>")
        html.append("</tbody></table>")
        return Markup("".join(html))

    def _analyze_overtime(self, employees, start_date, end_date):
        """Calculates worked hours beyond the expected hours from the employee's calendar."""
        overtime_data = []

        for emp in employees:
            if not emp.resource_calendar_id: continue
            
            expected_hours_per_day = emp.resource_calendar_id.hours_per_day
            if not expected_hours_per_day: continue

            attendances = self.env['hr.attendance'].sudo().search([
                ('employee_id', '=', emp.id),
                ('check_in', '>=', datetime.combine(start_date, datetime.min.time())),
                ('check_out', '<=', datetime.combine(end_date, datetime.max.time())),
            ])

            # Group worked hours by day
            daily_hours = defaultdict(float)
            for att in attendances:
                daily_hours[att.check_in.date()] += att.worked_hours

            total_overtime = 0.0
            for day, hours in daily_hours.items():
                if hours > expected_hours_per_day:
                    total_overtime += (hours - expected_hours_per_day)
            
            if total_overtime > 0:
                overtime_data.append({'name': emp.name, 'overtime': total_overtime})
        
        if not overtime_data:
            return self._format_text_as_html(f"I found no overtime recorded for the selected employees between {start_date.strftime('%b %d')} and {end_date.strftime('%b %d')}.")

        html = [f"<h3>Overtime Report ({start_date.strftime('%b %d')} to {end_date.strftime('%b %d')})</h3>"]
        html.append("<table class='o_list_view table table-condensed table-striped'><thead><tr><th>Employee</th><th class='text-right'>Total Overtime (Hours)</th></tr></thead><tbody>")
        for rec in sorted(overtime_data, key=lambda x: x['name']):
            html.append(f"<tr><td>{escape(rec['name'])}</td><td class='text-right'>{rec['overtime']:.2f}</td></tr>")
        html.append("</tbody></table>")
        return Markup("".join(html))

    def _analyze_absenteeism(self, employees, start_date, end_date):
        """Finds expected work days where no attendance was logged."""
        absentee_data = []
        for emp in employees:
            expected_days = self._get_expected_working_dates(emp, start_date, end_date)
            
            attendances = self.env['hr.attendance'].sudo().search([
                ('employee_id', '=', emp.id),
                ('check_in', '>=', datetime.combine(start_date, datetime.min.time())),
                ('check_in', '<=', datetime.combine(end_date, datetime.max.time())),
            ])
            
            present_days = {att.check_in.date() for att in attendances}
            absent_days = sorted(list(expected_days - present_days))
            
            if absent_days:
                absentee_data.append({'name': emp.name, 'dates': [d.strftime('%b %d (%a)') for d in absent_days]})

        if not absentee_data:
            return self._format_text_as_html(f"It appears all selected employees had perfect attendance between {start_date.strftime('%b %d')} and {end_date.strftime('%b %d')}.")
        
        html = [f"<h3>Absenteeism Report ({start_date.strftime('%b %d')} to {end_date.strftime('%b %d')})</h3>"]
        html.append("<table class='o_list_view table table-condensed table-striped'><thead><tr><th>Employee</th><th>Dates of Absence</th></tr></thead><tbody>")
        for rec in sorted(absentee_data, key=lambda x: x['name']):
            html.append(f"<tr><td>{escape(rec['name'])}</td><td>{', '.join(rec['dates'])}</td></tr>")
        html.append("</tbody></table>")
        return Markup("".join(html))
    
    # Add this NEW function in Section 3
    # In your ai_hr_chatbot.py file, replace this entire function
    # In your ai_hr_chatbot.py file, replace this entire function
    def _handle_missing_timesheet_report(self, intent_data):
        """
        Identifies projects where team members (or a specific employee) have not
        logged time on expected workdays.
        """
        date_range_str = intent_data.get('date_range_str', 'this week')
        employee_name = intent_data.get('employee_name')
        start_date, end_date = self._parse_date_range(date_range_str)

        manager = self._get_current_employee()
        if not manager:
            return self._format_text_as_html("I could not identify your employee record.")

        # --- Determine which employees to check ---
        employees_to_check = None
        report_title = "your team"

        if employee_name:
            found_employee = self._find_employee(employee_name)
            if not found_employee:
                return self._format_text_as_html(f"I could not find an employee named '{escape(employee_name)}' that you can view.")
            if len(found_employee) > 1:
                return self._format_text_as_html(f"I found multiple employees named '{escape(employee_name)}'. Please be more specific.")
            
            # <<< THIS IS THE FIX: A more robust security check >>>
            is_hr_manager = self._is_hr_manager()
            is_self_request = manager == found_employee
            is_direct_report = found_employee in manager.child_ids

            # Allow access if the user is an HR manager OR it's a self-request OR they manage the employee.
            if not (is_hr_manager or is_self_request or is_direct_report):
                return self._format_text_as_html(f"You do not have permission to view timesheet data for {escape(employee_name)}.")
            
            employees_to_check = found_employee
            report_title = found_employee.name
        else:
            # Default to the manager's whole team
            if not manager.child_ids:
                return self._format_text_as_html("You do not appear to have any direct reports to analyze.")
            employees_to_check = manager.child_ids
        # --- End of new logic ---

        all_timesheets = self.env['account.analytic.line'].sudo().search([('employee_id', 'in', employees_to_check.ids)])
        active_projects = all_timesheets.mapped('project_id')

        if not active_projects:
            return self._format_text_as_html(f"I could not find any projects that {report_title} has worked on.")

        missing_entries = defaultdict(lambda: defaultdict(list))

        for employee in employees_to_check:
            expected_work_days = self._get_expected_working_dates(employee, start_date, end_date)
            if not expected_work_days:
                continue

            logged_timesheets = self.env['account.analytic.line'].sudo().search([
                ('employee_id', '=', employee.id),
                ('date', '>=', start_date),
                ('date', '<=', end_date),
            ])
            logged_days_per_project = defaultdict(set)
            for ts in logged_timesheets:
                if ts.project_id:
                    logged_days_per_project[ts.project_id].add(ts.date)

            for project in active_projects:
                logged_days_for_project = logged_days_per_project.get(project, set())
                unlogged_days = expected_work_days - logged_days_for_project
                
                if unlogged_days and project in employee.analytic_line_ids.mapped('project_id'):
                    for day in sorted(list(unlogged_days)):
                        missing_entries[project.name][day.strftime('%b %d')].append(employee.name)

        if not missing_entries:
            return self._format_text_as_html(f"✅ It appears all timesheets were filled by {report_title} for all relevant projects between {start_date.strftime('%B %d')} and {end_date.strftime('%B %d')}.")
        
        html = [f"<h3>⚠️ Projects with Missing Timesheets for {escape(report_title)} ({start_date.strftime('%b %d')} - {end_date.strftime('%b %d')})</h3>"]
        for project_name, days in sorted(missing_entries.items()):
            html.append(f"<h4 style='margin-top:15px; font-weight:bold;'>Project: {escape(project_name)}</h4>")
            html.append("<ul style='list-style-type: disc; margin-left: 20px;'>")
            for day, employees in sorted(days.items()):
                html.append(f"<li><strong>{day}:</strong> Missing from {', '.join(employees)}</li>")
            html.append("</ul>")

        return Markup("".join(html))
    
    def _handle_policy_query(self):
        """
        Handles a query about company policies by returning a static, clickable list
        with links pointing to documents inside Odoo.
        """
        # 1. Define all policy information with the new links you created.
        policies = {
            "Work From Home Policy": {
                "description": "Guidelines for remote work arrangements.",
                "url": "/web/content/1842"  # <-- WFH Policy ID
            },
            "Asset Policy": {
                "description": "Rules regarding the use of company equipment.",
                "url": "/web/content/1841"  # <-- Asset Policy ID
            },
            "Harassment Policy": {
                "description": "Our zero-tolerance policy on workplace harassment.",
                "url": "/web/content/1840"  # <-- Harassment Policy ID
            },
            "Leave Policy": {
                "description": "Details on vacation, sick leave, and other time off.",
                "url": "/web/content/1839"  # <-- Leave Policy ID
            }
        }

        # 2. Start building the HTML response.
        html_parts = ["<p>Of course! Here are the main company policies. You can click on any of them to read the full details:</p>",
                      "<ul style='list-style-type: disc; margin-left: 20px; line-height: 1.6;'>"]

        # 3. Loop through the dictionary to create each list item.
        for title, details in policies.items():
            list_item = f"""
                <li style='margin-bottom: 12px;'>
                    <strong>{title}:</strong> {details['description']}<br>
                    <a href="{details['url']}" target="_blank" style="font-size: 0.9em;">
                        Read Rules & Regulations
                    </a>
                </li>
            """
            html_parts.append(list_item)

        html_parts.append("</ul>")

        return Markup("".join(html_parts))
    def _get_expected_working_dates(self, employee, start_date, end_date):
        """
        Calculates the set of dates an employee is expected to work based on their calendar.
        CORRECTED to handle date ranges in public holidays.
        """
        if not employee.resource_calendar_id:
            return set()

        calendar = employee.resource_calendar_id
        work_days = {int(att.dayofweek) for att in calendar.attendance_ids}
        
        # --- CORRECTED LOGIC for handling holiday date ranges ---
        public_holidays = set()
        for leave in calendar.global_leave_ids:
            leave_start_date = leave.date_from.date()
            leave_end_date = leave.date_to.date()
            
            # Iterate through each day of the holiday period
            current_holiday_date = leave_start_date
            while current_holiday_date <= leave_end_date:
                # Add the day to the set if it's within the report's date range
                if start_date <= current_holiday_date <= end_date:
                    public_holidays.add(current_holiday_date)
                current_holiday_date += timedelta(days=1)
        # --- End of corrected logic ---

        expected_dates = set()
        current_date = start_date
        while current_date <= end_date:
            if current_date.weekday() in work_days and current_date not in public_holidays:
                expected_dates.add(current_date)
            current_date += timedelta(days=1)
            
        return expected_dates
    def _get_field_label_map(self):
            """Creates a mapping of 'User Friendly Label': technical_field_name."""
            employee_fields = self.env['hr.employee'].fields_get()
            field_map = {
                field.get('string', name): name
                for name, field in employee_fields.items()
                if field.get('type') not in ['binary', 'one2many', 'many2many'] and not name.startswith('__')
            }
            
            return field_map
    
    # def _get_llm_intent_and_fields(self, user_input, history=None):
    #     """
    #     Prepares system prompt, adds chat history (only once),
    #     and sends to n8n webhook via _make_llm_call.
    #     Returns intent + fields.
    #     """

    #     # 🟢 Define system instructions
    #     system_prompt = """
    #     You are an expert HR assistant inside Odoo.
    #     Your task is to analyze the user's query and return structured JSON.

    #     ⚠️ RULES:
    #     - Always return ONLY valid JSON.
    #     - Do NOT add explanations, apologies, or extra text.
    #     - Output MUST be valid JSON or nothing.

    #     Output format:
    #     {
    #         "intent": "string",
    #         "fields": {
    #             "field_name": "value"
    #         }
    #     }

    #     Supported intents:
    #     "get_employee", "get_leave", "get_attendance",
    #     "get_salary", "get_recruitment", "get_policy",
    #     "greet", "goodbye", "unknown"
    #     """


    #     # 🟢 Append history only once
    #     if history:
    #         system_prompt += f"\nConversation history:\n{history}"

    #     try:
    #         _logger.info("SYSTEM PROMPT SENT TO N8N----->:\n%s", system_prompt)
    #         _logger.info("USER INPUT SENT TO N8N------->:\n%s", user_input)

    #         # Call webhook
    #         parsed = self._make_llm_call(system_prompt, user_input)

    #         # Validate response
    #         if not isinstance(parsed, dict):
    #             return {"intent": "unknown", "fields": {}}

    #         parsed.setdefault("intent", "unknown")
    #         parsed.setdefault("fields", {})

    #         return parsed

    #     except Exception as e:
    #         _logger.error(f"LLM call failed in _get_llm_intent_and_fields: {e}")
    #         return {"intent": "unknown", "fields": {}}

            
    

    # In ai_hr_chatbot.py, replace this function

    def _get_llm_intent_and_fields(self, user_input, history= None):
        """Full RAG for Admins: Asks the LLM to select from a list of user-friendly labels."""
        field_map = self._get_field_label_map()
        friendly_field_list = list(field_map.keys())
        updatable_fields_list = list(self._get_self_updatable_fields().keys())

        leave_types = self.env['hr.leave.type'].search([('requires_allocation', '=', 'yes')])
        leave_type_names = leave_types.mapped('name')
        history_prompt_section = ""
        if history:
            history_prompt_section = f"""
            # --- CONVERSATIONAL CONTEXT ---
            # This is the recent chat history. Use it to understand references like "their", "his", or "that person".
            # If the current question refers to a person mentioned in the history, use that person's name.
            {history}
            # -----------------------------
            """

        system_prompt = f"""
        You are an expert HR data analyst. Your job is to understand a user's question and determine the correct action.
        The current date is {datetime.now(timezone(self.env.context.get('tz', 'UTC'))).strftime('%Y-%m-%d')}.
        {history_prompt_section}

        You must determine the "intent".ther parameters. One key parameter is "is_vague_query".
        - If the user asks for general information without specifying fields (e.g., "details of", "info on", "show me"), set "is_vague_query" to true.
        - If they ask for specific fields (e.g., "what is the email and phone number for..."), set "is_vague_query" to false.
        
        Possible intents are: "request_leave,"get_company_policy","follow_up_request","get_missing_timesheet_report","get_employees_by_job","get_leave_report",get_attendance_report,"get_attendance_analysis", "get_payslip_info","get_timesheet_report",
        "get_leave_balance", "get_project_info", "get_visual_report","update_info", "get_team_report","get_timesheet", "get_employee_data", "greeting".

        Based on the intent, extract the following parameters:
        - For "follow_up_request": "new_format_request". This will be "list" if they ask for names/details, or "count" if they ask for a number.
        - For "get_employees_by_job": "job_title" and "report_format" (can be "count" or "list").
        - For "get_employment_duration": "employee_name". Default to "self" if the user asks about themselves.
        - For "get_leave_report": "date_str", and "report_format". The format can be "count" or "list". Default to "list" if the user doesn't specify. If the user asks "how many", "number of", "count of", etc., set the format to "count".
        - For "get_employee_data": "scope", "employee_name", "fields_to_retrieve", and "is_vague_query".
        - For "get_missing_timesheet_report": "date_range_str" and an optional "employee_name". If no name is specified, do not include the key.
        - For "get_leave_balance": "employee_name", and an optional "leave_type_str". If the user does not specify a leave type, do not include the key.
        -For "get_timesheet": "employee_name", "date_range_str".
        - For "get_timesheet_report": "employee_name", "date_range_str".
        -For "get_attendance_analysis":
          - "analysis_type": Must be one of ["lateness", "overtime", "absenteeism"].
          - "date_range_str": The period for the analysis (e.g., "last week", "this month").
          - "target_employees": Either "self", a specific "employee_name", or "team".
        - For "get_project_info":
          - "project_name" OR "employee_name".
          - "query_type": If the user asks for more than basic details, determine the type. Can be ["summary", "team_composition", "financials"]. Default to "summary" if unsure.
          
        - For "get_project_info": "project_name" OR "employee_name".
        - For "get_attendance_report": "employee_name" and "date_str".
        - For "get_visual_report": "report_type" (e.g., "leave_balance_chart").
        - For "request_leave": "leave_type_str", "start_date", and "end_date".
        - **CRITICAL RULE:** The 'leave_type_str' MUST be the closest possible match from the 'Available Leave Types' list. Do not choose a different type. If the user says "vacation", you MUST choose "Vacation".
        - You MUST resolve relative dates like "tomorrow" to the YYYY-MM-DD format.
        - For "get_payslip_info": "date_range_str".
        - For "update_info": "field_to_update" and "new_value".
        - For "get_team_report": "report_type". The report_type must be one of ["attendance_summary", "leave_balance"]. Also extract an optional "date_range_str".
        - For "get_employee_data": "scope", "employee_name", and "fields_to_retrieve".
        
        # Critical Rules
        1.  **Timesheet Intent**: If the query contains 'timesheet', 'time sheet', 'timsheet' (common misspelling), 'work log', or 'time log', the intent MUST be 'get_timesheet'.
        2.  **Time Analysis Intent**: If the query is analytical and asks about time spent, hours worked, or which project someone spent the "most time" on, the intent MUST also be 'get_timesheet_report' as it summarizes hours per project.
        3.  **Leave Type Matching**: For a 'request_leave' intent, the 'leave_type_str' MUST be the closest possible match from the 'Available Leave Types' list.
        4.  **Date Resolution**: You MUST resolve relative dates (e.g., "tomorrow", "last week") to the appropriate string or YYYY-MM-DD format. The current date is {datetime.now(timezone(self.env.context.get('tz', 'UTC'))).strftime('%Y-%m-%d')}.
        5.  **Self-Reference**: If the user refers to themselves ("my", "I", "mine") OR if no employee name is specified for a query that needs one, set "employee_name" to "self".
        6.  **Vague Queries**: For `get_employee_data`, if the user asks for general information without specifying fields (e.g., "details of", "info on"), set "is_vague_query" to true. Otherwise, set it to false.
        7.  **Defaults for Reports**: For intents that require a date or date range (like `get_timesheet_report`, `get_attendance_report`), if the user does NOT specify one, you MUST provide a default value. For a single day, default `date_str` to `"today"`. For a period, default `date_range_str` to `"this month"`.
        8.  **Follow-up Detection (REVISED AND CRITICAL)**: The `follow_up_request` intent should ONLY be used for short, conversational phrases that are meaningless on their own and lack a clear subject, like "and their names?", "what about the list?", "just the count please", "who are they?". A full question like "how many leave requests were there" or "who was late last week" is NOT a follow-up; it is a `get_leave_report` or `get_attendance_analysis` intent respectively.
        9.  **Absence Intent**: If the query asks "who is absent", "check for absence", "who was not present", or "who didn't come in", the intent MUST be 'get_leave_report'. This is a higher priority than other intents. Do NOT confuse it with an attendance report for a single person
       10. **Job Title Query Intent**: If the user's question is about finding employees with a specific job title (e.g., "how many developers", "list all managers"), the intent MUST be `get_employees_by_job`.
           - You must extract the **longest and most specific job title mentioned**. For example, if the user asks for "salesforce developer" or "odoo developer, you MUST extract "salesforce developer", not just "developer".
           - This intent has a higher priority than `get_employee_data`. Do NOT mistake a job title for an employee's name.
        11.  **Missing Timesheet Intent**: If the user asks which projects have "missing timesheets", "unfilled timesheets", or who "has not filled" their time, the intent MUST be `get_missing_timesheet_report`. You must extract the `date_range_str`.

        
        You MUST respond ONLY with a valid JSON object.

        Available Leave Types: {json.dumps(leave_type_names)}
        Available Fields for Retrieval: {json.dumps(friendly_field_list, indent=2)}
        Updatable Fields for Self-Service: {json.dumps(updatable_fields_list, indent=2)}

        # NEW CONTEXTUAL EXAMPLE:
        # History:
        # User: who is the manager of sohail
        # Bot: The manager for Mohd Sohail is Rohit Chaudhary.
        # Current Question: "and what is his phone number"
        # Your JSON: {{"intent": "get_employee_data", "scope": "single_employee", "employee_name": "Rohit Chaudhary", "fields_to_retrieve": ["Work Phone"], "is_vague_query": false}}
            
        Example 1 (Visual Report): "Show me a chart of my team's leave balances."
        Your JSON: {{"intent": "get_visual_report", "report_type": "leave_balance_chart"}}

        Example 2 (Leave Request): "I want to apply for a vacation from August 20, 2025, to August 25, 2025."
        Your JSON: {{"intent": "request_leave", "leave_type_str": "Vacation", "start_date": "2025-08-20", "end_date": "2025-08-25"}}
        
        Example 3 (Payslip): "show my payslip for last month"
        Your JSON: {{"intent": "get_payslip_info", "date_range_str": "last month"}}
        
        Example 4 (Update Info): "My mobile number is 9876543210."
        Your JSON: {{"intent": "update_info", "field_to_update": "Mobile", "new_value": "9876543210"}}
        
        Example 5 (Leave Balance): "what is the remaining leave balance of amit kumar"
        Your JSON: {{"intent": "get_leave_balance", "employee_name": "amit kumar"}}

        Example 5b (Leave Balance - Specific): "show me earned leaves for amit kumar"
        Your JSON: {{"intent": "get_leave_balance", "employee_name": "amit kumar", "leave_type_str": "Earned Leave"}}

        Example 6 (Attendance Report): "give me attendance of Lakshya for today"
        Your JSON: {{"intent": "get_attendance_report", "employee_name": "Lakshya", "date_str": "today"}}
        
        Example 7 (Vague Query): "give me details of lakshya"
        Your JSON: {{"intent": "get_employee_data", "scope": "single_employee", "employee_name": "lakshya", "fields_to_retrieve": [], "is_vague_query": true}}
    
        Example 8 (Specific Query): "what is the job title and manager for lakshya?"
        Your JSON: {{"intent": "get_employee_data", "scope": "single_employee", "employee_name": "lakshya", "fields_to_retrieve": ["Job Title", "Manager"], "is_vague_query": false}}
        
        Example 9 (Self-Query): "give me my attendance for today"
        Your JSON: {{"intent": "get_attendance_report", "employee_name": "self", "date_str": "today"}}
        
        Example 10 (Timesheet): "Timesheet of last month"
        Your JSON: {{"intent": "get_timesheet", "employee_name": "self", "date_range_str": "last month"}} 
        
        Example 11 (Attendance Analysis - Lateness): "Show me who was late in my team this week"
        Your JSON: {{"intent": "get_attendance_analysis", "analysis_type": "lateness", "date_range_str": "this week", "target_employees": "team"}}
        
        Example 12 (Attendance Analysis - Overtime): "Calculate overtime for Lakshya last month"
        Your JSON: {{"intent": "get_attendance_analysis", "analysis_type": "overtime", "date_range_str": "last month", "target_employees": "Lakshya"}}

        Example 12b (Attendance Analysis - Self-Absence): "on which days was I absent last month"
        Your JSON: {{"intent": "get_attendance_analysis", "analysis_type": "absenteeism", "date_range_str": "last month", "target_employees": "self"}}

        Example 13 (Project Insight - Team): "Who is working on the Apollo project?"
        Your JSON: {{"intent": "get_project_info", "project_name": "Apollo", "query_type": "team_composition"}}

        Example 14 (Project Insight - Financials): "Show me the financials for the Phoenix project"
        Your JSON: {{"intent": "get_project_info", "project_name": "Phoenix", "query_type": "financials"}}

        Example 15 (Leave Report): "Who is on leave today?"
        Your JSON: {{"intent": "get_leave_report", "date_str": "today"}}

        Example 16 (Leave Report - Count): "how many leave requests were there last month"
        Your JSON: {{"intent": "get_leave_report", "date_str": "last month", "report_format": "count"}}
    
        Example 17 (Leave Report - List): "show me who was on leave last month"
        Your JSON: {{"intent": "get_leave_report", "date_str": "last month", "report_format": "list"}}

        Example 18 (Follow-up - List): "give their names"
        Your JSON: {{"intent": "follow_up_request", "new_format_request": "list"}}

        Example 19 (Follow-up - Count): "ok just give me the number"
        Your JSON: {{"intent": "follow_up_request", "new_format_request": "count"}}

        Example 19b (Team Report - Leave): "show me the leave balance for my team"
        Your JSON: {{"intent": "get_team_report", "report_type": "leave_balance"}}

        Example 20 (Timesheet Analysis): "in which project did amit kumar spend more time"
        Your JSON: {{"intent": "get_timesheet_report", "employee_name": "amit kumar", "date_range_str": "this month"}}

        Example 21 (Absence Report): "who is absent today"
        Your JSON: {{"intent": "get_leave_report", "date_str": "today", "report_format": "list"}}

         Example 22 (Job Title Count): "how many managers are in the company?"
        Your JSON: {{"intent": "get_employees_by_job", "job_title": "Manager", "report_format": "count"}}

        Example 23 (Job Title List): "list all developers"
        Your JSON: {{"intent": "get_employees_by_job", "job_title": "Developer", "report_format": "list"}}

        Example 24 (Job Title List - Specific): "who are the salesforce developers"
        Your JSON: {{"intent": "get_employees_by_job", "job_title": "Salesforce Developer", "report_format": "list"}}
   
        Example 25 (Job Title List - Specific): "who are the odoo developers"
        Your JSON: {{"intent": "get_employees_by_job", "job_title": "odoo Developer", "report_format": "list"}}

        Example 26 (Missing Timesheet Report): "which projects have missing timesheets from last week"
        Your JSON: {{"intent": "get_missing_timesheet_report", "date_range_str": "last week"}}

        Example 27 (Missing Timesheet Report - Specific Employee): "show me which projects lakshya has not filled timesheets for this month"
        Your JSON: {{"intent": "get_missing_timesheet_report", "date_range_str": "this month", "employee_name": "lakshya"}}

        Example 28 (Policy Query): "what are the company policies?"
        Your JSON: {{"intent": "get_company_policy"}}

        Example 29 (Employment Duration): "how many months have I worked here?"
        Your JSON: {{"intent": "get_employment_duration", "employee_name": "self"}}

        Example 30 (Employment Duration for Others): "When did Lakshya Srivastava start?"
        Your JSON: {{"intent": "get_employment_duration", "employee_name": "Lakshya Srivastava"}}
    

        """
        
        return self._make_llm_call(system_prompt, user_input)
    

    def _get_llm_topic(self, user_input):
        """Topic-Based RAG for Employees: Asks the LLM to select a general topic."""
        system_prompt = """
        You are an expert at understanding user requests. Your job is to determine the general topic of the user's question and extract the full name of any employee mentioned.
        If the user says "my" or "mine", the employee_name is "self".
        You MUST respond ONLY with a valid JSON object.

        Available Topics:
        - "contact_info": For questions about email, phone number, address.
        - "job_details": For questions about job title, department, manager, or start date.
        - "leave_balance": For questions about remaining leaves or time off.
        - "greeting": If the user is just saying hello or asking for help.

        Example: "what is the phone number for Mohd Sohail?"
        Your JSON: {"topic": "contact_info", "employee_name": "Mohd Sohail"}
        """
        return self._make_llm_call(system_prompt, user_input)
    


    def _make_llm_call(self, system_prompt, user_input):
        """Makes a request to the LLM with a self-correction retry mechanism."""
        headers = {"Authorization": f"Bearer {self._get_api_key()}", "Content-Type": "application/json"}
        
        for attempt in range(2):
            messages = [{"role": "system", "content": system_prompt}, {"role": "user", "content": user_input}]
            body = {"model": self._get_ai_model(), "messages": messages, "response_format": {"type": "json_object"}}
            
            res = requests.post("https://api.mistral.ai/v1/chat/completions", headers=headers, json=body, timeout=30)
            res.raise_for_status()
            response_json = res.json()
            
            if 'choices' not in response_json or not response_json['choices']:
                _logger.error(f"OpenRouter returned an invalid response (missing 'choices'): {response_json}")
                raise ValueError("Invalid response format from AI service.")
                
            response_text = response_json['choices'][0]['message']['content']
            
            try:
                return json.loads(response_text)
            except json.JSONDecodeError:
                _logger.warning(f"LLM did not return valid JSON on attempt {attempt + 1}. Raw response: '{response_text}'")
                if attempt == 0:
                    system_prompt += "\n\nCRITICAL: Your previous response was not valid JSON. You MUST respond with a valid JSON object this time."
                else:
                    raise ValueError("LLM returned non-JSON response after multiple attempts.")
        
        raise ValueError("LLM failed to produce a valid response.")



    # In your AIHRChatbot class, replace the old function with this new one

    # def _make_llm_call(self, system_prompt, user_input):
    #     """
    #     Makes a request to the n8n workflow which then calls the LLM.
    #     This keeps the API key secure and out of the Odoo code.
    #     """
    #     # PASTE YOUR N8N PRODUCTION WEBHOOK URL HERE
    #     n8n_webhook_url = "https://csl123.app.n8n.cloud/webhook/ccff09c1-149a-40c4-ab97-10991562e732"

    #     # This is the new data structure n8n expects
    #     body = {
    #         "system_prompt": system_prompt,
    #         "user_input": user_input
    #     }
        
    #     # Headers are simpler, no API key needed
    #     headers = {"Content-Type": "application/json"}

    #     for attempt in range(2):
    #         try:
    #             res = requests.post(n8n_webhook_url, headers=headers, json=body, timeout=30)
    #             res.raise_for_status() # Raises an exception for bad status codes (4xx or 5xx)
                
    #             response_data = res.json()
                
    #             # Parse the response from our n8n 'Set' node
    #             response_text = response_data.get('llm_response')
          
    #             if not response_text:
    #                 _logger.warning(f"n8n did not return 'llm_response' on attempt {attempt + 1}. Raw response: '{response_data}'")
    #                 continue # Retry if the response format is wrong

    #             clean = response_text.strip()
    #     # Fix common issues with escaped newlines
    #             clean = clean.replace("\\n", "").replace("\n", "")

    #             # The response from n8n is already a JSON object (from the LLM),
    #             # so we can return it directly after parsing.
    #             try:
    #                 return json.loads(response_text)
    #             except json.JSONDecodeError:
    #                 return {
    #                     "llm_response": response_text,
    #                     "intent": "unknown"
    #                 }
                
    #         except requests.RequestException as e:
    #             _logger.error(f"Failed to connect to n8n webhook on attempt {attempt + 1}: {e}")
    #             if attempt == 1: # If it's the last attempt
    #                 raise
    #         except json.JSONDecodeError as e:
    #             _logger.warning(f"Failed to decode JSON from n8n on attempt {attempt + 1}: {e}. Raw response: '{res.text}'")
    #             if attempt == 1:
    #                 raise ValueError("n8n returned a non-JSON response after multiple attempts.")

    #     raise ValueError("n8n workflow failed to produce a valid response after multiple attempts.")

    def _get_fields_for_topic(self, topic):
        """Maps a topic to a predefined list of fields for the employee flow."""
        topic_map = {
            'contact_info': ['work_email', 'work_phone', 'mobile_phone'],
            'job_details': ['job_title', 'department_id', 'parent_id', 'coach_id', 'first_contract_date'],
            'leave_balance': ['leave_balance'],
        }
        return topic_map.get(topic, [])
    
    def _retrieve_employee_data(self, employee, requested_fields):
        """
        MODIFIED: Grants managers full data access for their direct reports,
        equivalent to HR access for that employee.
        """
        is_self_request = employee == self._get_current_employee()
        is_direct_manager = self._is_manager_of(employee)
        print(f"is manager------>", is_direct_manager)

        allowed_fields = []
        denied_fields = []

        # The logic is now simplified: if the user is an HR manager, viewing their own
        # profile, OR is a direct manager of the target employee, they get full access.
        if self._is_hr_manager() or is_self_request or is_direct_manager:
            allowed_fields = requested_fields
            print("allowed field are====>", allowed_fields)
        else:
            # If none of the above, the user can only see public fields.
            public_fields = self._get_public_fields()
            for field in requested_fields:
                if field in public_fields:
                    allowed_fields.append(field)
                else:
                    # The field is not public, and the user is not a manager, so deny it.
                    denied_fields.append(field)

        data = {'name': employee.name}
        
        # If any fields were denied (for non-managers viewing non-public info)
        if denied_fields:
            field_map = self._get_field_label_map()
            denied_labels = [label for label, name in field_map.items() if name in denied_fields]
            data['access_denied_fields'] = denied_labels

        for field in allowed_fields:
            if not hasattr(employee, field): continue
            value = getattr(employee, field)
            # Use the field's "string" (its user-friendly label) for the output
            field_label = self.env['hr.employee']._fields[field].string if field in self.env['hr.employee']._fields else field
            
            if field == 'leave_balance': data[field_label] = self._get_leave_balance_as_text(employee)
            elif isinstance(value, self.env['res.partner.bank'].__class__):
                # Special handling for bank account one2many fields
                data[field_label] = value[0].acc_number if value else "No bank account on file."
            elif isinstance(value, models.BaseModel):
                # For relational fields like department or manager
                data[field_label] = value.sudo().display_name or ''
            elif isinstance(value, (datetime, date)):
                # Format dates to be more readable
                data[field_label] = value.strftime('%B %d, %Y')
            elif value:
                # For all other simple field types
                data[field_label] = value
                
        return data
    
    def _handle_employment_duration_query(self, intent_data):
        """Calculates and formats the employment duration for an employee."""
        employee_name = intent_data.get('employee_name', 'self')
        employee = self._find_employee(employee_name)

        if not employee:
            return self._format_text_as_html("I couldn't find that employee record.")
        if len(employee) > 1:
            return self._format_text_as_html(f"I found multiple employees named '{escape(employee_name)}'. Please be more specific.")

        # Odoo's 'hr.employee' model usually stores the first start date here.
        # You can change 'first_contract_date' if your field has a different name.
        start_date = employee.first_contract_date
        if not start_date:
            return self._format_text_as_html(f"I'm sorry, I couldn't find a start date for {escape(employee.name)}.")

        today = date.today()
        delta = relativedelta(today, start_date)

        # Calculate total completed months for a direct answer
        total_months = delta.years * 12 + delta.months
        
        # Build a more descriptive string for a detailed answer
        duration_parts = []
        if delta.years > 0:
            duration_parts.append(f"{delta.years} year{'s' if delta.years > 1 else ''}")
        if delta.months > 0:
            duration_parts.append(f"{delta.months} month{'s' if delta.months > 1 else ''}")
        if delta.days > 0:
            duration_parts.append(f"{delta.days} day{'s' if delta.days > 1 else ''}")
        
        duration_str = ", ".join(duration_parts) if duration_parts else "less than a day"

        response_html = f"""
        <p>Certainly! Here is the employment duration for <strong>{escape(employee.name)}</strong>:</p>
        <ul>
            <li><strong>Start Date:</strong> {start_date.strftime('%B %d, %Y')}</li>
            <li><strong>Total Completed Months:</strong> {total_months}</li>
            <li><strong>Full Tenure:</strong> {duration_str}</li>
        </ul>
        """
        return Markup(response_html)
        
    # def _retrieve_employee_data(self, employee, requested_fields):
    #     """
    #     MODIFIED: Securely gets data and now also tracks which fields were denied
    #     due to insufficient permissions. Also allows managers to see their team's data.
    #     """
    #     is_self_request = employee == self._get_current_employee()
    #     is_direct_manager = self._is_manager_of(employee)  # <-- ADD THIS NEW CHECK

    #     allowed_fields = []
    #     denied_fields = []

    #     # UPDATE THE CONDITION TO INCLUDE THE NEW CHECK
    #     if self._is_hr_manager() or is_self_request or is_direct_manager:
    #         allowed_fields = requested_fields
    #     else:
    #         public_fields = self._get_public_fields()
    #         for field in requested_fields:
    #             if field in public_fields:
    #                 allowed_fields.append(field)
    #             else:
    #                 denied_fields.append(field)

    #     data = {'name': employee.name}
        
    #     if denied_fields:
    #         field_map = self._get_field_label_map()
    #         denied_labels = [label for label, name in field_map.items() if name in denied_fields]
    #         data['access_denied_fields'] = denied_labels

    #     for field in allowed_fields:
    #         if not hasattr(employee, field): continue
    #         value = getattr(employee, field)
    #         field_label = self.env['hr.employee']._fields[field].string if field in self.env['hr.employee']._fields else field
            
    #         if field == 'leave_balance': data[field_label] = self._get_leave_balance_as_text(employee)
    #         elif isinstance(value, self.env['res.partner.bank'].__class__):
    #             data[field_label] = value[0].acc_number if value else "No bank account on file."
    #         elif isinstance(value, models.BaseModel):
    #             data[field_label] = value.display_name or ''
    #         elif isinstance(value, (datetime, date)):
    #             data[field_label] = value.strftime('%B %d, %Y')
    #         elif value:
    #             data[field_label] = value
                
    #     return data

    # def _retrieve_employee_data(self, employee, requested_fields):
    #     """
    #     MODIFIED: Securely gets data and now also tracks which fields were denied
    #     due to insufficient permissions.
    #     """
    #     is_self_request = employee == self._get_current_employee()
        
    #     allowed_fields = []
    #     denied_fields = []

    #     if self._is_hr_manager() or is_self_request:
    #         allowed_fields = requested_fields
    #     else:
    #         public_fields = self._get_public_fields()
    #         for field in requested_fields:
    #             if field in public_fields:
    #                 allowed_fields.append(field)
    #             else:
    #                 denied_fields.append(field)

    #     data = {'name': employee.name}
        
    #     # NEW: If any fields were denied, add this information to the data context.
    #     if denied_fields:
    #         field_map = self._get_field_label_map()
    #         denied_labels = [label for label, name in field_map.items() if name in denied_fields]
    #         data['access_denied_fields'] = denied_labels

    #     for field in allowed_fields:
    #         if not hasattr(employee, field): continue
    #         value = getattr(employee, field)
    #         field_label = self.env['hr.employee']._fields[field].string if field in self.env['hr.employee']._fields else field
            
    #         if field == 'leave_balance': data[field_label] = self._get_leave_balance_as_text(employee)
    #         elif isinstance(value, self.env['res.partner.bank'].__class__):
    #             data[field_label] = value[0].acc_number if value else "No bank account on file."
    #         elif isinstance(value, models.BaseModel):
    #             data[field_label] = value.display_name or ''
    #         elif isinstance(value, (datetime, date)):
    #             data[field_label] = value.strftime('%B %d, %Y')
    #         elif value:
    #             data[field_label] = value
    #     return data

    def _generate_response_from_data(self, original_question, retrieved_data):
        """
        MODIFIED: The prompt now instructs the AI on how to handle access denied fields.
        """
        system_prompt = f"""
        You are a direct and efficient HR data assistant. Your ONLY job is to answer the user's question using the data provided.
        
        **CRITICAL RULES:**
        1. You MUST answer the user's original question directly.
        2. You MUST use ONLY the data provided in the "Data you MUST use" section.
        3. Do NOT greet the user or offer additional help.
        4. Keep the answer as short and concise as possible.
        5. If the data provided is empty or does not contain the answer, state that you do not have that specific information.
        6. **NEW RULE:** If the data contains an 'access_denied_fields' key, you MUST inform the user that they do not have permission to view that specific information. Do not say the data is missing; explicitly state it is a permission issue.

        **Example for Rule 6:**
        - User Question: "what is the bank account for Aman Pratap Singh?"
        - Provided Data: {{"name": "Aman Pratap Singh", "access_denied_fields": ["Bank Account Number"]}}
        - Your Correct Response: "I'm sorry, but you do not have permission to view the Bank Account Number for Aman Pratap Singh."

        User's Original Question: "{escape(original_question)}"
        Data you MUST use:
        {json.dumps(retrieved_data, indent=2)}
        """
        response_data = self._make_llm_call(system_prompt, original_question)
        return self._format_text_as_html(response_data)
    
    # Add this new helper function, e.g., after the other handlers in Section 3
    
    # Add this new function in Section 5

    def _format_data_as_list(self, data_dict):
        """Takes a dictionary of data and formats it as a clean HTML bulleted list."""
        if not data_dict:
            return self._format_text_as_html("I couldn't find any details for this request.")

        # Use .pop() to get the name for the title and remove it from the dictionary
        name = data_dict.pop('name', 'the employee')
        if not data_dict:
            return self._format_text_as_html(
                f"I found the employee **{escape(name)}**, but I don't have the specific information you requested for them."
        )
        
        html_parts = [f"<p>Here are the details for <strong>{escape(name)}</strong>:</p>"]
        html_parts.append("<ul style='list-style-type: disc; margin-left: 20px;'>")

        for key, value in data_dict.items():
            if value: # Only show fields that have a value
                html_parts.append(f"<li><strong>{escape(key)}:</strong> {escape(value)}</li>")
                
        html_parts.append("</ul>")
        if len(html_parts) <= 2:
         return self._format_text_as_html(
            f"I found the employee **{escape(name)}**, but the information you requested is not available."
        )
        
        return Markup("".join(html_parts))

    def _execute_single_employee_query(self, employee, question, intent_data):
        """
        Executes the data retrieval and response generation for a single, non-ambiguous employee.
        """
       
        requested_labels = intent_data.get('fields_to_retrieve', [])
        field_map = self._get_field_label_map()
        requested_fields = [field_map.get(label) for label in requested_labels if label in field_map]
        if not requested_fields:
            return self._format_text_as_html(
                f"I'm sorry, I couldn't identify the specific information you're asking for. "
                f"Please try rephrasing your question."
        )
                
        retrieved_data = self._retrieve_employee_data(employee, requested_fields)
        return self._format_data_as_list(retrieved_data)

    # --- 5. Helper & Utility Functions ---
    def _find_employee(self, name):
        """
        MODIFIED: Finds employees by name. Returns a recordset which can be
        empty, contain one record, or contain multiple records if ambiguous.
        """
        if name and name.lower() == 'self':
            return self._get_current_employee()
        if not name:
            return self.env['hr.employee'].browse() # Return empty recordset

        viewable_employees = self._get_viewable_employees()

        # Use a case-insensitive search
        searched_employee = viewable_employees.filtered(lambda emp: name.lower() in emp.name.lower())

        return searched_employee
    

    def handle_greeting(self):
        employee = self._get_current_employee()
        user_name = employee.name.split(' ')[0] if employee else self.env.user.name
        greeting = self._get_time_based_greeting()
        response_parts = [f"👋 {greeting}, {escape(user_name)}! I am your AI HR Assistant."]
        response_parts.append("You can ask me any question about our employees.")
        return Markup("<br/>".join(response_parts))

# In your ai_hr_chatbot.py, replace this entire function
    def _get_leave_balance_as_text(self, employee, leave_type_str=None):
        """
        Calculates and aggregates leave balances.
        - If leave_type_str is provided, it filters for that specific leave type.
        - It correctly sums multiple allocations of the same type.
        """
        domain = [
            ('employee_id', '=', employee.id),
            ('state', '=', 'validate')
        ]
        # If a specific leave type is requested, add it to the search domain
        if leave_type_str:
            domain.append(('holiday_status_id.name', 'ilike', leave_type_str))

        allocations = self.env['hr.leave.allocation'].sudo().search(domain)
        
        if not allocations:
            if leave_type_str:
                return f"No '{leave_type_str}' allocations found."
            return "No leave allocations found."

        # Use a dictionary to aggregate balances by leave type name
        balance_map = defaultdict(float)
        for alloc in allocations:
            balance_map[alloc.holiday_status_id.name] += alloc.number_of_days_display
        
        # Format the aggregated balances into clean text lines
        balance_lines = [
            f"- {name}: {balance} remaining" 
            for name, balance in sorted(balance_map.items())
        ]

        return "\n".join(balance_lines)

    def _format_text_as_html(self, text):
        escaped_text = escape(str(text)).replace('\n', '<br/>')
        return Markup(f"<p>{escaped_text}</p>")
        
    def _get_time_based_greeting(self):
        user_tz = timezone(self.env.user.tz or 'UTC')
        hour = datetime.now(user_tz).hour
        if 5 <= hour < 12: return _("Good morning")
        if 12 <= hour < 17: return _("Good afternoon")
        return _("Good evening")
        
    def _get_or_create_session(self, session_id=None):
        if session_id:
            session = self.env['ai.hr.chatbot.session'].browse(session_id)
            if session.exists() and session.user_id.id == self.env.uid:
                return session
        self.env['ai.hr.chatbot.session'].search([('user_id', '=', self.env.uid)]).write({'active': False})
        return self.env['ai.hr.chatbot.session'].create({'user_id': self.env.uid})

    @api.model
    def get_chat_history(self, target_user_id=None):
        """Fetches chat history, respecting user permissions."""
        # Use the new function to get only the employees the user can see
        viewable_employees = self._get_viewable_employees()
        print(f"Viewable Employees: {[emp.name for emp in viewable_employees]}################################")
        viewable_users = viewable_employees.mapped('user_id')
        user_list_for_ui = [{'id': user.id, 'name': user.name} for user in viewable_users if user]
        
        user_to_display = self.env.user
        if target_user_id and target_user_id != self.env.uid:
            # Check if the target user is in the list of users the current user can view
            if target_user_id not in viewable_users.ids:
                raise AccessError(_("You do not have permission to view this user's chat history."))
            user_to_display = self.env['res.users'].browse(target_user_id)
            
        session = self.env['ai.hr.chatbot.session'].search([('user_id', '=', user_to_display.id)], order='write_date desc', limit=1)
        response_data = {'session_id': None, 'messages': [], 'viewable_users': user_list_for_ui, 'current_chat_user_id': user_to_display.id, 'logged_in_user_id': self.env.uid}
        
        if session:
            messages = self.env['ai.hr.chatbot.message'].search([('session_id', '=', session.id)], order='create_date asc')
            grouped_history, last_message_date = [], None
            user_tz = timezone(self.env.user.tz or 'UTC')
            for msg in messages:
                msg_date_local = msg.create_date.astimezone(user_tz).date()
                if msg_date_local != last_message_date:
                    today = datetime.now(user_tz).date()
                    if msg_date_local == today: date_display = _("Today")
                    elif msg_date_local == today - timedelta(days=1): date_display = _("Yesterday")
                    else: date_display = msg_date_local.strftime('%B %d, %Y')
                    grouped_history.append({'type': 'date_separator', 'content': date_display, 'id': f"date-{msg_date_local.isoformat()}"})
                    last_message_date = msg_date_local
                grouped_history.append({'author': msg.author, 'content': msg.content, 'id': msg.id, 'format': msg.message_format})
            response_data['session_id'], response_data['messages'] = session.id, grouped_history
            
        return response_data


