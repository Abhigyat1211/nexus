from django.db import migrations


def create_general(apps, schema_editor):
    Workspace = apps.get_model("workspaces", "Workspace")
    Channel = apps.get_model("chat", "ChatChannel")
    for workspace in Workspace.objects.using(schema_editor.connection.alias).iterator():
        Channel.objects.using(schema_editor.connection.alias).get_or_create(
            workspace_id=workspace.pk, name="general", defaults={"created_by_id": workspace.created_by_id})


class Migration(migrations.Migration):
    dependencies = [("chat", "0001_initial")]
    operations = [migrations.RunPython(create_general, migrations.RunPython.noop)]
