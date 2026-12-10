Set up a ControlDesk project and experiment.

**Parameters:**
- Project path: ${project_path}
- Project name: ${project_name}
- Platform: ${platform_name}

**Steps — execute in order:**

1. Call `controldesk_project_list_recent` to see the most recently used projects    (sorted by last-modified timestamp, mirrors ControlDesk's Recent    section). Each entry includes root_path, name, full_path,    last_modified_utc, and experiments (experiment names on disk).
   - If the recent list is empty, call `controldesk_project_manage` with action='list' for a full    enumeration across all roots.
   - If both lists are empty, call `controldesk_project_root_manage` with action='list' to check    registered roots. If no roots exist, call `controldesk_project_root_manage` with action='add' first.
2. Call `controldesk_project_manage` with action='exists'${name_arg} to check if the target project exists.
3. If opening an existing project from a non-active root: call    `controldesk_project_root_manage` with action='activate' with the root_path from step 1 first.
4. ${open_or_create}
5. Call `controldesk_project_manage` with action='get_info' to confirm the project is loaded and report    its name, path, and active experiment.
6. If a platform name was provided: call `controldesk_platform_manage` with action='add'${platform_arg}    to register the platform, then call `controldesk_platform_connect`${platform_arg}.
7. Call `controldesk_project_experiment_manage` with action='list' to see existing experiments.
8. If no suitable experiment exists: call `controldesk_project_experiment_manage` with action='create' with an    appropriate name.
9. Call `controldesk_project_experiment_manage` with action='activate' to make the experiment active.
10. Call `controldesk_project_manage` with action='save' to persist the project configuration.
11. To back up the project: call `controldesk_project_backup_manage` with action='backup' to create an archive.
12. Report: project name, active experiment, registered platforms,     and save status.
