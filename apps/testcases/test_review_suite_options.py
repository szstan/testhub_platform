from django.contrib.auth import get_user_model
from django.test import TestCase
from rest_framework.test import APIClient

from apps.projects.models import Project
from apps.testcases.models import TestCase as ManualCase


class SuiteCaseOptionPaginationTests(TestCase):
    def test_title_id_order_covers_every_page_with_duplicate_titles_and_acl(self):
        user = get_user_model().objects.create_user(username='suite-options-owner')
        outsider = get_user_model().objects.create_user(username='suite-options-outsider')
        project = Project.objects.create(name='Suite options', owner=user)
        private = Project.objects.create(name='Private suite options', owner=outsider)
        ManualCase.objects.bulk_create([
            ManualCase(project=project, author=user,
                       title='A repeated title' if index % 2 else 'Z repeated title',
                       expected_result='ok') for index in range(105)
        ])
        own = list(ManualCase.objects.filter(project=project).order_by('title', 'pk'))
        foreign = ManualCase.objects.create(project=private, author=outsider,
                                           title='A private case', expected_result='ok')
        client = APIClient()
        client.force_authenticate(user)
        expected = [row.pk for row in sorted(own, key=lambda row: (row.title, row.pk))]
        seen = []
        for page in (1, 2):
            response = client.get('/api/testcases/', {
                'project': project.pk, 'ordering': 'title,id', 'page_size': 100, 'page': page,
            })
            self.assertEqual(response.status_code, 200, response.data)
            self.assertEqual(response.data['count'], 105)
            seen.extend(row['id'] for row in response.data['results'])
        self.assertEqual(seen, expected)
        self.assertNotIn(foreign.pk, seen)
