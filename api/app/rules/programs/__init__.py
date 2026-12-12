"""Program rules, one module (or package) per program area.

Modules here register their rules with ``app.rules.REGISTRY`` when imported;
``app.rules.load_rules()`` imports them all (the golden-case runner does this).
"""
