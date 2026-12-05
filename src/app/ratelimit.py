"""
Limiteur de débit des formulaires : au-delà d'un nombre d'envois par adresse IP et par fenêtre de temps, la requête
reçoit une réponse 429 (« Trop de demandes ») avec l'en-tête `Retry-After`.

Les compteurs vivent dans le cache « limites » de Django (voir `CACHES` dans core/settings.py). En production, c'est un dossier
partagé entre les processus Gunicorn : un compteur en mémoire locale laisserait chaque processus compter à part.
Chaque compteur garde la fin de sa fenêtre avec sa valeur : `cache.incr()` n'est pas utilisé, car sur un cache en fichiers
il ramène la durée de vie à 5 minutes, quelle que soit la fenêtre voulue.
Seuls les envois (POST) sont comptés ; l'affichage des pages n'est jamais limité.
"""
import hashlib
import math
import re
import time
from functools import wraps

from django.conf import settings
from django.core.cache import caches
from django.shortcuts import render

from . import content
from . import seo as referencement


def adresse_client(request):
    """Adresse IP de la personne. Derrière Nginx, `X-Real-IP` (écrit par Nginx lui-même) remplace l'adresse du socket."""
    adresse = request.META.get('REMOTE_ADDR', '')
    if not settings.DEBUG:
        adresse = request.META.get('HTTP_X_REAL_IP') or adresse
    return re.sub(r'[^0-9a-fA-F:.]', '', adresse)[:45] or 'inconnue'


def _cle(portee, identifiant):
    return 'rl:' + portee + ':' + hashlib.sha256(identifiant.encode('utf-8')).hexdigest()[:32]


def attente(portee, identifiant, maximum, fenetre):
    """Compte un envoi. Renvoie 0 s'il est accepté, sinon le nombre de secondes à attendre avant de réessayer.
    La fenêtre s'ouvre au premier envoi : réessayer pendant un blocage ne la prolonge pas."""
    cache = caches['limites']
    cle = _cle(portee, identifiant)
    maintenant = time.time()
    n, echeance = cache.get(cle) or (0, 0)
    if echeance <= maintenant:
        n, echeance = 0, maintenant + fenetre
    restant = max(1, math.ceil(echeance - maintenant))
    cache.set(cle, (n + 1, echeance), restant)
    return 0 if n + 1 <= maximum else restant


def _duree(secondes):
    if secondes < 60:
        return 'quelques secondes'
    minutes = math.ceil(secondes / 60)
    return f'{minutes} minute{"s" if minutes > 1 else ""}'


def reponse_trop_de_demandes(request, secondes):
    page = dict(content.PAGE_429)
    page['texte'] = page['texte'].format(duree=_duree(secondes))
    reponse = render(request, 'app/layout/429.html', {'page': page, 'seo': referencement.construire(request, None)},
                     status=429)
    reponse['Retry-After'] = str(secondes)
    return reponse


def limiter(portee, maximum, fenetre):
    """Décorateur de vue : au plus `maximum` envois (POST) par adresse IP et par `fenetre` secondes."""
    def decorateur(vue):
        @wraps(vue)
        def enveloppe(request, *args, **kwargs):
            if request.method == 'POST':
                secondes = attente(portee, adresse_client(request), maximum, fenetre)
                if secondes:
                    return reponse_trop_de_demandes(request, secondes)
            return vue(request, *args, **kwargs)
        return enveloppe
    return decorateur


# Connexion à l'administration : par adresse IP (essais en rafale) et par identifiant (attaque répartie sur plusieurs IP)
CONNEXION_PAR_IP = (10, 15 * 60)
CONNEXION_PAR_IDENTIFIANT = (5, 15 * 60)


def limiter_connexion(vue):
    @wraps(vue)
    def enveloppe(request, *args, **kwargs):
        if request.method == 'POST':
            secondes = attente('connexion-ip', adresse_client(request), *CONNEXION_PAR_IP)
            identifiant = request.POST.get('username', '').strip().lower()[:150]
            if identifiant:
                secondes = max(secondes, attente('connexion-id', identifiant, *CONNEXION_PAR_IDENTIFIANT))
            if secondes:
                return reponse_trop_de_demandes(request, secondes)
        return vue(request, *args, **kwargs)
    return enveloppe
