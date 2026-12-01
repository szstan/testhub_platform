from django.urls import reverse
from rest_framework import status
from rest_framework.test import APIClient, APITestCase

from apps.defects.models import Defect
from apps.projects.models import Project, ProjectMember
from apps.users.models import User


class DefectCapabilityDtoTests(APITestCase):
    def setUp(self):
        self.client = APIClient()
        self.owner = User.objects.create_user(username='capability-owner', password='pass123456')
        self.tester = User.objects.create_user(username='capability-tester', password='pass123456')
        self.developer = User.objects.create_user(username='capability-developer', password='pass123456')
        self.viewer = User.objects.create_user(username='capability-viewer', password='pass123456')
        self.reporter = User.objects.create_user(username='capability-reporter', password='pass123456')
        self.project = Project.objects.create(name='Capability project', owner=self.owner)
        ProjectMember.objects.create(project=self.project, user=self.tester, role='tester')
        ProjectMember.objects.create(project=self.project, user=self.developer, role='developer')
        ProjectMember.objects.create(project=self.project, user=self.viewer, role='viewer')
        self.defect = Defect.objects.create(
            title='Capability sample',
            project=self.project,
            reporter=self.owner,
            status='new',
        )
        self.url = reverse('defects-detail', args=[self.defect.pk])

    def test_detail_exposes_only_actions_authorized_for_actor_and_current_state(self):
        self.client.force_authenticate(self.tester)
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, status.HTTP_200_OK)
        capabilities = response.data['capabilities']
        self.assertEqual(capabilities['project_role'], 'tester')
        self.assertEqual(capabilities['status_actions'], ['assign'])
        self.assertTrue(capabilities['can_comment'])
        self.assertTrue(capabilities['can_upload_attachment'])

        self.defect.status = 'verified'
        self.defect.save(update_fields=['status'])
        response = self.client.get(self.url)
        self.assertEqual(response.status_code, status.HTTP_200_OK)
        self.assertEqual(response.data['capabilities']['status_actions'], ['verify', 'reopen', 'close'])

    def test_viewer_and_reporter_capabilities_preserve_project_and_personal_access(self):
        self.client.force_authenticate(self.viewer)
        viewer_response = self.client.get(self.url)
        self.assertEqual(viewer_response.status_code, status.HTTP_200_OK)
        self.assertEqual(viewer_response.data['capabilities']['status_actions'], [])
        self.assertFalse(viewer_response.data['capabilities']['can_edit'])
        self.assertFalse(viewer_response.data['capabilities']['can_comment'])
        self.assertFalse(viewer_response.data['capabilities']['can_upload_attachment'])

        personal_project = Project.objects.create(name='Personal access only', owner=self.owner)
        personal_defect = Defect.objects.create(
            title='Reporter-owned action', project=personal_project, reporter=self.reporter,
        )
        self.client.force_authenticate(self.reporter)
        reporter_response = self.client.get(reverse('defects-detail', args=[personal_defect.pk]))
        self.assertEqual(reporter_response.status_code, status.HTTP_200_OK)
        capabilities = reporter_response.data['capabilities']
        self.assertIsNone(capabilities['project_role'])
        self.assertEqual(capabilities['actor_roles'], ['reporter'])
        self.assertEqual(capabilities['status_actions'], ['assign'])
        self.assertFalse(capabilities['can_edit'])
        self.assertTrue(capabilities['can_comment'])
        self.assertTrue(capabilities['can_upload_attachment'])
