from rest_framework import serializers


class StrictInput(serializers.Serializer):
    def to_internal_value(self, data):
        # DRF normally ignores unknown fields. Reject attempted privilege changes.
        if isinstance(data, dict):
            errors = {key: ["Unknown field."] for key in data.keys() - self.fields.keys()}
            for key in data.keys() & self.fields.keys():
                if isinstance(self.fields[key], serializers.IntegerField):
                    if type(data[key]) is not int:
                        errors[key] = ["Expected an integer."]
                elif not isinstance(data[key], str):
                    errors[key] = ["Expected a string."]
            if errors:
                raise serializers.ValidationError(errors)
        return super().to_internal_value(data)
