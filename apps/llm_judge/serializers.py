"""智能评分器 DRF 序列化器。"""
import json

from django.db import transaction
from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from .models import Rubric, RubricDimension, RubricRule, JudgeRecord, JudgeBatch


class RubricDimensionSerializer(serializers.ModelSerializer):
    class Meta:
        model = RubricDimension
        fields = '__all__'


class RubricRuleSerializer(serializers.ModelSerializer):
    class Meta:
        model = RubricRule
        fields = '__all__'


class RubricDimensionCreateSerializer(serializers.ModelSerializer):
    rubric = serializers.PrimaryKeyRelatedField(read_only=True)

    class Meta:
        model = RubricDimension
        fields = '__all__'
        validators = []


class RubricRuleCreateSerializer(serializers.ModelSerializer):
    rubric = serializers.PrimaryKeyRelatedField(read_only=True)

    class Meta:
        model = RubricRule
        fields = '__all__'
        validators = []


class RubricSerializer(serializers.ModelSerializer):
    dimensions = RubricDimensionSerializer(many=True, read_only=True)
    rules = RubricRuleSerializer(many=True, read_only=True)
    dimension_count = serializers.IntegerField(source='dimensions.count', read_only=True)
    rule_count = serializers.IntegerField(source='rules.count', read_only=True)

    class Meta:
        model = Rubric
        fields = '__all__'


class RubricCreateSerializer(serializers.ModelSerializer):
    """创建 Rubric：支持同时传入 dimensions 和 rules（嵌套创建/复制预设模板）。"""
    dimensions = RubricDimensionCreateSerializer(many=True, required=False)
    rules = RubricRuleCreateSerializer(many=True, required=False)
    clone_from = serializers.IntegerField(required=False, write_only=True, help_text='从指定 Rubric ID 复制模板')

    class Meta:
        model = Rubric
        fields = '__all__'

    @transaction.atomic
    def create(self, validated_data):
        dimensions_data = validated_data.pop('dimensions', [])
        rules_data = validated_data.pop('rules', [])
        clone_from = validated_data.pop('clone_from', None)

        rubric = Rubric.objects.create(**validated_data)

        # 复制预设模板
        if clone_from:
            src = Rubric.objects.filter(pk=clone_from).first()
            if src:
                for d in src.dimensions.all():
                    RubricDimension.objects.create(rubric=rubric, dim_key=d.dim_key, name=d.name,
                                                   dim_type=d.dim_type, weight=d.weight,
                                                   anchor_text=d.anchor_text, vetoable=d.vetoable,
                                                   sort_order=d.sort_order)
                for r in src.rules.all():
                    RubricRule.objects.create(rubric=rubric, rule_key=r.rule_key, name=r.name,
                                              enabled=r.enabled, severity=r.severity, is_veto=r.is_veto,
                                              fallback_mode=r.fallback_mode, params=r.params,
                                              sort_order=r.sort_order)
        else:
            for d in dimensions_data:
                RubricDimension.objects.create(rubric=rubric, **d)
            for r in rules_data:
                RubricRule.objects.create(rubric=rubric, **r)
        return rubric


class JudgeRecordSerializer(serializers.ModelSerializer):
    rubric_name = serializers.CharField(source='rubric.name', read_only=True, default='')
    batch_id = serializers.IntegerField(source='batch.id', read_only=True, default=None)

    class Meta:
        model = JudgeRecord
        fields = '__all__'


class JudgeBatchSerializer(serializers.ModelSerializer):
    rubric_name = serializers.CharField(source='rubric.name', read_only=True, default='')
    records_count = serializers.IntegerField(source='records.count', read_only=True)
    results_buffer = serializers.SerializerMethodField()

    class Meta:
        model = JudgeBatch
        fields = '__all__'
        extra_kwargs = {
            'worker_attempt_token': {'write_only': True},
            'worker_heartbeat_at': {'write_only': True},
            'worker_lease_expires_at': {'write_only': True},
            'worker_recovery_attempts': {'write_only': True},
        }

    @extend_schema_field(serializers.JSONField())
    def get_results_buffer(self, obj):
        rows = list(obj.case_results.all())
        if rows:
            return [row.result for row in rows]
        return obj.results_buffer or []


class JudgeSingleRequestSerializer(serializers.Serializer):
    """单条评分入参。"""
    question = serializers.CharField(max_length=20000)
    answer = serializers.CharField(max_length=50000)
    ground_truth = serializers.JSONField(required=False, allow_null=True)
    auto_gt = serializers.BooleanField(required=False, default=False)
    rubric = serializers.IntegerField(required=False, help_text='Rubric ID；不传则用默认')
    context = serializers.JSONField(required=False, default=dict)

    def validate(self, attrs):
        for field in ('ground_truth', 'context'):
            value = attrs.get(field)
            if value is None:
                continue
            try:
                if len(json.dumps(value, ensure_ascii=False, default=str)) > 100000:
                    raise serializers.ValidationError({field: 'JSON 内容不能超过 100KB'})
            except (TypeError, ValueError) as exc:
                raise serializers.ValidationError({field: 'JSON 内容无效'}) from exc
        ground_truth = attrs.get('ground_truth') or {}
        for item in ground_truth.get('values', []) if isinstance(ground_truth, dict) else []:
            if isinstance(item, dict) and 'value' in item:
                try:
                    float(item['value'])
                except (TypeError, ValueError) as exc:
                    raise serializers.ValidationError({'ground_truth': 'values.value 必须是数字'}) from exc
        return attrs


class JudgeBatchRequestSerializer(serializers.Serializer):
    """批量评分入参。"""
    name = serializers.CharField(required=False, allow_blank=True, default='')
    rubric = serializers.IntegerField(required=False)
    cases = serializers.ListField(child=serializers.JSONField(), min_length=1)

    def validate_cases(self, cases):
        try:
            if len(json.dumps(cases, ensure_ascii=False, default=str)) > 10 * 1024 * 1024:
                raise serializers.ValidationError('批量评分请求总大小不能超过 10MB')
        except (TypeError, ValueError) as exc:
            raise serializers.ValidationError('批量评分数据无法序列化') from exc

        normalized_cases = []
        for i, case in enumerate(cases):
            if not isinstance(case, dict):
                raise serializers.ValidationError(f'第 {i+1} 条用例格式错误：应为 JSON 对象')
            single = JudgeSingleRequestSerializer(data=case)
            if not single.is_valid():
                raise serializers.ValidationError({str(i): single.errors})

            question = case.get('question')
            answer = case.get('answer')
            if not isinstance(question, str) or not question.strip():
                raise serializers.ValidationError(f'第 {i+1} 条用例 question 必须是非空字符串')
            if not isinstance(answer, str) or not answer.strip():
                raise serializers.ValidationError(f'第 {i+1} 条用例 answer 必须是非空字符串')
            if len(question) > 20000 or len(answer) > 50000:
                raise serializers.ValidationError(f'第 {i+1} 条用例文本过长')

            normalized = dict(case)
            if 'rubric' in single.validated_data:
                normalized['rubric'] = single.validated_data['rubric']
            normalized_cases.append(normalized)
        return normalized_cases


# ============================================================
# 知识库维护 Serializers
# ============================================================
from .models import KnowledgeBase, KBCompany, KBReportPeriod, KBMetric, KBMetricValue
from .kb_service import lock_value_references


class KBMetricValueSerializer(serializers.ModelSerializer):
    metric_name = serializers.CharField(source='metric.name', read_only=True)
    period_name = serializers.CharField(source='period.name', read_only=True)
    company_name = serializers.CharField(source='company.name', read_only=True)

    class Meta:
        model = KBMetricValue
        fields = '__all__'

    def validate(self, attrs):
        references = [
            attrs.get(field, getattr(self.instance, field, None))
            for field in ('company', 'period', 'metric')
        ]
        kb_ids = {reference.kb_id for reference in references if reference is not None}
        if len(kb_ids) > 1:
            raise serializers.ValidationError('主体、报告期和指标必须属于同一知识库。')
        return attrs

    @transaction.atomic
    def save(self, **kwargs):
        # A parent can move between is_valid() and save(). Pin the effective
        # references first, in the same order as bulk import, then the value.
        fields = ('company', 'period', 'metric')
        ids = [
            self.validated_data[field].pk if field in self.validated_data else getattr(self.instance, field + '_id')
            for field in fields
        ]
        try:
            references = lock_value_references(*ids)
            if self.instance is not None:
                current = KBMetricValue.objects.select_for_update().get(pk=self.instance.pk)
                if any(getattr(current, field + '_id') != getattr(self.instance, field + '_id')
                       for field in fields):
                    raise serializers.ValidationError('数值关联已改变，请刷新后重试。')
                self.instance = current
        except (KBCompany.DoesNotExist, KBReportPeriod.DoesNotExist, KBMetric.DoesNotExist,
                KBMetricValue.DoesNotExist) as exc:
            raise serializers.ValidationError('数值或关联记录已不存在，请刷新后重试。') from exc
        locked = dict(zip(fields, references))
        self.validate(locked)
        return super().save(**kwargs, **locked)


class KBParentSerializer(serializers.ModelSerializer):
    @transaction.atomic
    def update(self, instance, validated_data):
        current = self.Meta.model.objects.select_for_update().filter(pk=instance.pk).first()
        if current is None:
            raise serializers.ValidationError('关联记录已不存在，请刷新后重试。')
        target = validated_data.get('kb')
        if target and target.pk != current.kb_id and current.metric_values.select_for_update().exists():
            raise serializers.ValidationError({'kb': '已有数值引用，不能单独移动到其他知识库。'})
        if hasattr(instance, 'metric_count'):
            # The plain locked row does not carry the company view's annotation.
            current.metric_count = current.metric_values.count()
        return super().update(current, validated_data)


class KBCompanySerializer(KBParentSerializer):
    metric_count = serializers.IntegerField(read_only=True, default=0)

    class Meta:
        model = KBCompany
        fields = '__all__'


class KBReportPeriodSerializer(KBParentSerializer):
    class Meta:
        model = KBReportPeriod
        fields = '__all__'


class KBMetricSerializer(KBParentSerializer):
    class Meta:
        model = KBMetric
        fields = '__all__'


class KnowledgeBaseSerializer(serializers.ModelSerializer):
    company_count = serializers.IntegerField(read_only=True, default=0)
    metric_count = serializers.IntegerField(read_only=True, default=0)
    period_count = serializers.IntegerField(read_only=True, default=0)
    value_count = serializers.IntegerField(read_only=True, default=0)
    domain_label = serializers.CharField(source='get_domain_display', read_only=True)

    class Meta:
        model = KnowledgeBase
        fields = ['id','name','domain','domain_label','description','is_default','is_active',
                  'updated_by','created_at','updated_at',
                  'company_count','period_count','metric_count','value_count']
        read_only_fields = ['is_active','updated_by','created_at','updated_at',
                            'company_count','period_count','metric_count','value_count','domain_label']

    def validate_name(self, value):
        if len((value or '').strip()) < 2:
            raise serializers.ValidationError('知识库名称至少 2 个字符')
        return (value or '').strip()

    def validate_domain(self, value):
        valid = {c[0] for c in Rubric.DOMAIN_CHOICES}
        if value not in valid:
            raise serializers.ValidationError(f'领域非法，必须是: {sorted(valid)}')
        return value

    def create(self, validated_data):
        domain = validated_data.get('domain') or 'finance'
        if validated_data.get('is_default'):
            KnowledgeBase.objects.filter(domain=domain, is_default=True).update(is_default=False)
        return super().create(validated_data)

    def update(self, instance, validated_data):
        new_domain = validated_data.get('domain') or instance.domain
        if validated_data.get('is_default') and not (instance.is_default and instance.domain == new_domain):
            KnowledgeBase.objects.filter(domain=new_domain, is_default=True).exclude(pk=instance.pk).update(is_default=False)
        return super().update(instance, validated_data)


class KBParseTextRequestSerializer(serializers.Serializer):
    """从非结构化文本解析成结构化 KB 数据。"""
    kb = serializers.IntegerField(help_text='知识库ID')
    text = serializers.CharField(help_text='待解析文本，例如：贵州茅台 2024年报：营收 1741.4 亿，归母净利润 862.3 亿，毛利率 92%。')
    company = serializers.CharField(required=False, default='', help_text='可选：强制指定主体（标准名），未填时从文本中模糊匹配')
    period = serializers.CharField(required=False, default='', help_text='可选：强制指定报告期（标准名）')


class KBImportRequestSerializer(serializers.Serializer):
    """将解析出的结构化数据批量写入 KB。"""
    kb = serializers.IntegerField()
    companies = serializers.ListField(child=serializers.JSONField(), required=False, default=list)
    periods = serializers.ListField(child=serializers.JSONField(), required=False, default=list)
    metrics = serializers.ListField(child=serializers.JSONField(), required=False, default=list)
    values = serializers.ListField(child=serializers.JSONField(), required=False, default=list)


class BatchUploadResponseSerializer(serializers.Serializer):
    """文件上传解析结果。"""
    filename = serializers.CharField()
    total_rows = serializers.IntegerField()
    valid_rows = serializers.IntegerField()
    errors = serializers.ListField(child=serializers.CharField())
    preview = serializers.ListField(child=serializers.JSONField())
    cases = serializers.ListField(child=serializers.JSONField())
