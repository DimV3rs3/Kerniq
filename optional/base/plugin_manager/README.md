# Plugin manager

This plugin ships with Kerniq. It searches GitHub for other plugins, installs one, and updates an installed copy.

The model can call `plugin_search`, `plugin_install`, and `plugin_update`. It cannot remove a plugin and it cannot turn a plugin on or off. `plugin_update` only reports unless `apply` is true.

Search looks for the words you type plus `kerniq plugin` in the repository name, description, and README. A GitHub topic is not enough.

Removal stays in Plugins settings and in `kerniq plugins remove`.
