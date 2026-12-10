app_name = "neogen_nexus"
app_title = "NeoGen Nexus"
app_publisher = "NeoGen"
app_description = "Distribution and configuration layer for NeoGen ecosystem"
app_email = "neogen.informatica@gmail.com"
app_license = "gpl-3.0"

required_apps = ["erpnext", "ogun"]

fixtures = [
    {
        "dt": "Workspace",
        "filters": [["module", "=", "Ogun"]]
    },
    {
        # Os papéis (Role) vêm do app ogun; aqui ficam só os perfis que
        # combinam esses papéis com os do ERPNext.
        "dt": "Role Profile",
        "filters": [["role_profile", "in", ["Gestor", "Técnico", "Vendedor"]]]
    },
    {
        "dt": "Number Card",
        "filters": [["module", "=", "NeoGen Nexus"]]
    },
    {
        # Campos extras de Item (preços e estoque) e de Stock Entry (motivos).
        "dt": "Custom Field",
        "filters": [["module", "=", "NeoGen Nexus"]]
    },
    {
        # Esconde opening_stock / valuation_rate / standard_rate / is_stock_item
        # do Item (estoque e preço vêm dos campos e tabelas da NeoGen).
        "dt": "Property Setter",
        "filters": [["module", "=", "NeoGen Nexus"]]
    }
]

# Apps
# ------------------

# required_apps = []

# Each item in the list will be shown as an app in the apps page
# add_to_apps_screen = [
# 	{
# 		"name": "neogen_nexus",
# 		"logo": "/assets/neogen_nexus/logo.png",
# 		"title": "NeoGen Nexus",
# 		"route": "/neogen_nexus",
# 		"has_permission": "neogen_nexus.api.permission.has_app_permission"
# 	}
# ]

# Includes in <head>
# ------------------

# include js, css files in header of desk.html
# app_include_css = "/assets/neogen_nexus/css/neogen_nexus.css"
# app_include_js = "/assets/neogen_nexus/js/neogen_nexus.js"

# include js, css files in header of web template
# web_include_css = "/assets/neogen_nexus/css/neogen_nexus.css"
# web_include_js = "/assets/neogen_nexus/js/neogen_nexus.js"

# include custom scss in every website theme (without file extension ".scss")
# website_theme_scss = "neogen_nexus/public/scss/website"

# include js, css files in header of web form
# webform_include_js = {"doctype": "public/js/doctype.js"}
# webform_include_css = {"doctype": "public/css/doctype.css"}

# include js in page
# page_js = {"page" : "public/js/file.js"}

# include js in doctype views
# doctype_js = {"doctype" : "public/js/doctype.js"}
doctype_js = {"Item": "public/js/item.js"}
# doctype_list_js = {"doctype" : "public/js/doctype_list.js"}
# doctype_tree_js = {"doctype" : "public/js/doctype_tree.js"}
# doctype_calendar_js = {"doctype" : "public/js/doctype_calendar.js"}

# Svg Icons
# ------------------
# include app icons in desk
# app_include_icons = "neogen_nexus/public/icons.svg"

# Home Pages
# ----------

# application home page (will override Website Settings)
# home_page = "login"

# website user home page (by Role)
# role_home_page = {
# 	"Role": "home_page"
# }

# Generators
# ----------

# automatically create page for each record of this doctype
# website_generators = ["Web Page"]

# Jinja
# ----------

# add methods and filters to jinja environment
# jinja = {
# 	"methods": "neogen_nexus.utils.jinja_methods",
# 	"filters": "neogen_nexus.utils.jinja_filters"
# }

# Installation
# ------------

# before_install = "neogen_nexus.install.before_install"
# after_install = "neogen_nexus.install.after_install"

# Uninstallation
# ------------

# before_uninstall = "neogen_nexus.uninstall.before_uninstall"
# after_uninstall = "neogen_nexus.uninstall.after_uninstall"

# Integration Setup
# ------------------
# To set up dependencies/integrations with other apps
# Name of the app being installed is passed as an argument

# before_app_install = "neogen_nexus.utils.before_app_install"
# after_app_install = "neogen_nexus.utils.after_app_install"

# Integration Cleanup
# -------------------
# To clean up dependencies/integrations with other apps
# Name of the app being uninstalled is passed as an argument

# before_app_uninstall = "neogen_nexus.utils.before_app_uninstall"
# after_app_uninstall = "neogen_nexus.utils.after_app_uninstall"

# Desk Notifications
# ------------------
# See frappe.core.notifications.get_notification_config

# notification_config = "neogen_nexus.notifications.get_notification_config"

# Permissions
# -----------
# Permissions evaluated in scripted ways

# permission_query_conditions = {
# 	"Event": "frappe.desk.doctype.event.event.get_permission_query_conditions",
# }
#
# has_permission = {
# 	"Event": "frappe.desk.doctype.event.event.has_permission",
# }

# DocType Class
# ---------------
# Override standard doctype classes

# override_doctype_class = {
# 	"ToDo": "custom_app.overrides.CustomToDo"
# }

# Document Events
# ---------------
# Hook on document methods and events

doc_events = {
	"Item": {
		"onload": "neogen_nexus.neogen_nexus.item.onload",
		"before_validate": "neogen_nexus.neogen_nexus.item.before_validate",
		"validate": "neogen_nexus.neogen_nexus.item.validate",
		"after_insert": "neogen_nexus.neogen_nexus.item.after_insert",
		"on_update": "neogen_nexus.neogen_nexus.item.on_update",
	},
}

# doc_events = {
# 	"*": {
# 		"on_update": "method",
# 		"on_cancel": "method",
# 		"on_trash": "method"
# 	}
# }

# Scheduled Tasks
# ---------------

# scheduler_events = {
# 	"all": [
# 		"neogen_nexus.tasks.all"
# 	],
# 	"daily": [
# 		"neogen_nexus.tasks.daily"
# 	],
# 	"hourly": [
# 		"neogen_nexus.tasks.hourly"
# 	],
# 	"weekly": [
# 		"neogen_nexus.tasks.weekly"
# 	],
# 	"monthly": [
# 		"neogen_nexus.tasks.monthly"
# 	],
# }

# Testing
# -------

# before_tests = "neogen_nexus.install.before_tests"

# Overriding Methods
# ------------------------------
#
# override_whitelisted_methods = {
# 	"frappe.desk.doctype.event.event.get_events": "neogen_nexus.event.get_events"
# }
#
# each overriding function accepts a `data` argument;
# generated from the base implementation of the doctype dashboard,
# along with any modifications made in other Frappe apps
# override_doctype_dashboards = {
# 	"Task": "neogen_nexus.task.get_dashboard_data"
# }

# exempt linked doctypes from being automatically cancelled
#
# auto_cancel_exempted_doctypes = ["Auto Repeat"]

# Ignore links to specified DocTypes when deleting documents
# -----------------------------------------------------------

# ignore_links_on_delete = ["Communication", "ToDo"]

# Request Events
# ----------------
# before_request = ["neogen_nexus.utils.before_request"]
# after_request = ["neogen_nexus.utils.after_request"]

# Job Events
# ----------
# before_job = ["neogen_nexus.utils.before_job"]
# after_job = ["neogen_nexus.utils.after_job"]

# User Data Protection
# --------------------

# user_data_fields = [
# 	{
# 		"doctype": "{doctype_1}",
# 		"filter_by": "{filter_by}",
# 		"redact_fields": ["{field_1}", "{field_2}"],
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_2}",
# 		"filter_by": "{filter_by}",
# 		"partial": 1,
# 	},
# 	{
# 		"doctype": "{doctype_3}",
# 		"strict": False,
# 	},
# 	{
# 		"doctype": "{doctype_4}"
# 	}
# ]

# Authentication and authorization
# --------------------------------

# auth_hooks = [
# 	"neogen_nexus.auth.validate"
# ]

# Automatically update python controller files with type annotations for this app.
# export_python_type_annotations = True

# default_log_clearing_doctypes = {
# 	"Logging DocType Name": 30  # days to retain logs
# }

# Translation
# ------------
# List of apps whose translatable strings should be excluded from this app's translations.
# ignore_translatable_strings_from = []

