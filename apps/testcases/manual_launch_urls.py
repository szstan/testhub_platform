from django.urls import include, path

urlpatterns = [
    path('api/testcases/', include('apps.testcases.urls')),
    path('api/reviews/', include('apps.reviews.urls')),
    path('api/testsuites/', include('apps.testsuites.urls')),
]
