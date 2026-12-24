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
                elif isinstance(self.fields[key], serializers.ListField) and isinstance(
                        self.fields[key].child, serializers.UUIDField):
                    if not isinstance(data[key], list) or any(not isinstance(i, str) for i in data[key]):
                        errors[key] = ["Expected an array of UUID strings."]
                elif isinstance(self.fields[key], serializers.ListField):
                    if not isinstance(data[key], list) or any(type(i) is not int for i in data[key]):
                        errors[key] = ["Expected an array of integer IDs."]
                elif not isinstance(data[key], str):
                    errors[key] = ["Expected a string."]
            if errors:
                raise serializers.ValidationError(errors)
        return super().to_internal_value(data)
