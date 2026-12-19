from django.urls import path

from . import views


urlpatterns = [
    path('', views.home, name='home'),
    path('fund-usage/', views.fund_usage, name='fund_usage'),
    path('about/', views.about, name='about'),
    path('education/', views.education, name='education'),
    path('gallery/', views.gallery, name='gallery'),
    path('news/', views.news, name='news'),
    path('contact/', views.contact, name='contact'),
    path('join/', views.join, name='join'),
    path('volunteers/', views.volunteers, name='volunteers'),
    path('donation/', views.donation, name='donation'),
    path('cron/fetch-news/', views.cron_fetch_news, name='cron_fetch_news'),
    path('cron/fetch-schemes/', views.cron_fetch_schemes, name='cron_fetch_schemes'),
    path('artisan-support/', views.artisan_support, name='artisan_support'),
    path('healthz/', views.healthz, name='healthz'),
]