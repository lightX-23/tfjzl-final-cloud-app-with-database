from django.shortcuts import render, get_object_or_404, redirect
from django.http import HttpResponseRedirect
from django.urls import reverse
from django.views import generic
from django.contrib.auth import login, logout, authenticate
from django.contrib.auth.models import User
from django.contrib.auth.decorators import login_required
from django.db import transaction
from .models import Course, Enrollment, Submission, Choice
import logging

logger=logging.getLogger(__name__)

def registration_request(request):
    context={}
    if request.method=='GET': return render(request,'onlinecourse/user_registration_bootstrap.html',context)
    username=request.POST['username']; password=request.POST['psw']
    first_name=request.POST['firstname']; last_name=request.POST['lastname']
    if User.objects.filter(username=username).exists():
        context['message']="User already exists."
        return render(request,'onlinecourse/user_registration_bootstrap.html',context)
    user=User.objects.create_user(username=username,first_name=first_name,last_name=last_name,password=password)
    login(request,user)
    return redirect("onlinecourse:index")

def login_request(request):
    context={}
    if request.method=="POST":
        user=authenticate(username=request.POST['username'],password=request.POST['psw'])
        if user is not None:
            login(request,user)
            return redirect('onlinecourse:index')
        context['message']="Invalid username or password."
    return render(request,'onlinecourse/user_login_bootstrap.html',context)

def logout_request(request):
    logout(request)
    return redirect('onlinecourse:index')

def check_if_enrolled(user,course):
    return user.is_authenticated and Enrollment.objects.filter(user=user,course=course).exists()

class CourseListView(generic.ListView):
    template_name='onlinecourse/course_list_bootstrap.html'
    context_object_name='course_list'
    def get_queryset(self):
        courses=Course.objects.order_by('-total_enrollment')[:10]
        for course in courses: course.is_enrolled=check_if_enrolled(self.request.user,course)
        return courses

class CourseDetailView(generic.DetailView):
    model=Course
    template_name='onlinecourse/course_details_bootstrap.html'
    def get_context_data(self,**kwargs):
        context=super().get_context_data(**kwargs)
        context['is_enrolled']=check_if_enrolled(self.request.user,self.object)
        return context

def enroll(request,course_id):
    course=get_object_or_404(Course,pk=course_id)
    if request.user.is_authenticated and not check_if_enrolled(request.user,course):
        Enrollment.objects.create(user=request.user,course=course,mode='honor')
        course.total_enrollment+=1
        course.save(update_fields=['total_enrollment'])
    return HttpResponseRedirect(reverse('onlinecourse:course_details',args=(course.id,)))

def extract_answers(request):
    answers=[]
    for key in request.POST:
        if key.startswith('choice_'):
            for value in request.POST.getlist(key):
                try: answers.append(int(value))
                except (TypeError,ValueError): continue
    return answers

@login_required
@transaction.atomic
def submit(request,course_id):
    course=get_object_or_404(Course,pk=course_id)
    if request.method!='POST': return redirect('onlinecourse:course_details',pk=course.id)
    enrollment=get_object_or_404(Enrollment,user=request.user,course=course)
    submission=Submission.objects.create(enrollment=enrollment)
    valid_choices=Choice.objects.filter(id__in=extract_answers(request),question__course=course)
    submission.choices.set(valid_choices)
    questions=list(course.questions.prefetch_related('choices'))
    # The result view is responsible for calculating and saving the score.
    return redirect('onlinecourse:show_exam_result',course_id=course.id,submission_id=submission.id)

@login_required
def show_exam_result(request,course_id,submission_id):
    course=get_object_or_404(Course,pk=course_id)
    submission=get_object_or_404(Submission,pk=submission_id,enrollment__course=course,enrollment__user=request.user)
    # Recalculate the score here so the result page owns the grading logic.
    selected_ids = set(submission.choices.values_list('id', flat=True))
    questions = list(course.questions.prefetch_related('choices'))
    possible = sum(max(question.grade, 0) for question in questions)
    earned = sum(
        max(question.grade, 0)
        for question in questions
        if question.is_get_score(selected_ids)
    )
    grade = (earned / possible * 100) if possible else 0
    submission.grade = grade
    submission.save(update_fields=['grade'])

    results=[]
    for question in course.questions.prefetch_related('choices'):
        choices=list(question.choices.all())
        correct_ids={c.id for c in choices if c.is_correct}
        chosen_ids={c.id for c in choices if c.id in selected_ids}
        results.append({'question':question,'choices':choices,'selected_ids':chosen_ids,'is_correct':bool(correct_ids) and chosen_ids==correct_ids})
    context = {
        'course': course,
        'submission': submission,
        'grade': grade,
        'results': results,
        'passed': grade > 80,
        # Expose selected choice IDs for the result template/rubric.
        'selected_ids': selected_ids,
        'selected_choice_ids': selected_ids,
    }
    return render(request, 'onlinecourse/exam_result_bootstrap.html', context)
