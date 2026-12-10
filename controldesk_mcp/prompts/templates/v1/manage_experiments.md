Manage experiments in the active ControlDesk project.

**Parameters:**
- Experiment name: ${experiment_name}

**Available experiment operations:**

**Create / activate:**
1. Call `controldesk_project_experiment_manage` with action='list' to see existing experiments.
2. Call `controldesk_project_experiment_manage` with action='create'${exp_arg} to create a new experiment.
3. Call `controldesk_project_experiment_manage` with action='activate'${exp_arg} to make an experiment active.
4. Call `controldesk_project_experiment_manage` with action='get_info' to inspect the active experiment.

**Rename / clone:**
5. Call `controldesk_project_experiment_io_manage` with action='rename' to rename the active experiment.
6. Call `controldesk_project_experiment_io_manage` with action='save_as' to create a named copy of the current    experiment (useful for branching configurations).

**Import / export:**
7. Call `controldesk_project_experiment_io_manage` with action='export' to export the active experiment to a .DSA    archive for sharing or backup.
8. Call `controldesk_project_experiment_io_manage` with action='import' to restore an experiment from a .DSA archive    into the current project.

**Remove:**
9. Call `controldesk_project_experiment_manage` with action='remove'${exp_arg} to permanently delete an experiment    from the project.

10. Call `controldesk_project_manage` with action='save' after any structural changes to persist them.
11. Report: experiments affected and current experiment list.
