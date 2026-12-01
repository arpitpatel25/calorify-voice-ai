"""
Side-effect imports that populate :mod:`calorify.core.registry`.

Importing each module triggers its ``__init__.py`` which calls
``registry.register()``. Anything that later calls ``registry.get(name)``
or ``registry.get_all()`` — FastAPI app, SQS-triggered Lambda workers,
scheduled workers, scripts — must import this module once at startup.

Before this file existed, ``calorify/app/server.py`` held the canonical
list inline and the Lambda workers forgot to re-do it, which meant
``event_storage.py`` got ``Module with id 'training' not found`` in
production despite the FastAPI app working fine.

Adding a new app module? Add one line here — every entry point picks
it up automatically.
"""

# ruff: noqa: F401

import calorify.app.alcohol
import calorify.app.body_composition
import calorify.app.caffeine
import calorify.app.competition
import calorify.app.contextual
import calorify.app.energy
import calorify.app.hunger_satiety
import calorify.app.illness
import calorify.app.injury
import calorify.app.menstrual_cycle
import calorify.app.mental_state
import calorify.app.nutrition
import calorify.app.recovery
import calorify.app.sleep
import calorify.app.supplements
import calorify.app.training
