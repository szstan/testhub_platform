from rest_framework import serializers


class DocsListItemResponseSerializer(serializers.Serializer):
    name = serializers.CharField(help_text='相对 docs-center/ 的 Markdown 路径，使用 / 分隔。')
    title = serializers.CharField()
    size = serializers.IntegerField(help_text='文件大小，单位为字节。')
    updated_at = serializers.IntegerField(help_text='Unix 时间戳，单位为秒。')


class DocsListResponseSerializer(serializers.Serializer):
    items = DocsListItemResponseSerializer(many=True)
    total = serializers.IntegerField()


class DocsContentResponseSerializer(serializers.Serializer):
    name = serializers.CharField()
    title = serializers.CharField()
    content = serializers.CharField()


class DocsErrorResponseSerializer(serializers.Serializer):
    error = serializers.CharField()
