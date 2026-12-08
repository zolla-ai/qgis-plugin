# -*- coding: utf-8 -*-
"""Zolla.ai - Scheda del terreno (plugin QGIS)."""


def classFactory(iface):
    from .plugin import ZollaPlugin
    return ZollaPlugin(iface)
