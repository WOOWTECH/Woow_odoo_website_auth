# -*- coding: utf-8 -*-
from . import controllers
from . import models


def uninstall_hook(env):
    env['woow.website.auth.rule']._handover_to_page_visibility()
