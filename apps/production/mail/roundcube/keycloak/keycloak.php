<?php

/**
 * Signs people in with Keycloak, beside Roundcube's own form. The button leads to
 * /sso/webmail, behind the mail's sign-in (../../sign-in): there Mailu's front asks
 * Mailu who it is and sends the request on here, with the mailbox and a token instead
 * of a password (../../mailu/mailu-agent-secret.yaml). Mailu checks the token like a password, so
 * these headers are worth nothing without a valid one.
 */
class keycloak extends rcube_plugin
{
    public function init()
    {
        $this->add_hook('startup', [$this, 'startup']);
        $this->add_hook('authenticate', [$this, 'authenticate']);
        $this->add_hook('login_after', [$this, 'login_after']);
        $this->add_hook('login_failed', [$this, 'login_failed']);
        $this->add_hook('loginform_content', [$this, 'loginform_content']);
    }

    public function startup($args)
    {
        if ($this->has_token()) {
            if (!empty($_SESSION['user_id'])) {
                $this->leave();
            }
            $args['task'] = $args['action'] = 'login';
        }

        // Mailu takes the token on these ports only, and the password on the others
        // (../deployment.yaml), where it slows down guessing.
        if ($this->has_token() || !empty($_SESSION['keycloak'])) {
            $config = rcmail::get_instance()->config;
            $config->set('imap_host', 'tls://mailu-front:10143');
            $config->set('smtp_host', 'tls://mailu-front:10025');
            $config->set('managesieve_host', 'tls://mailu-front:14190');
        }

        return $args;
    }

    public function authenticate($args)
    {
        if ($this->has_token()) {
            rcmail::get_instance()->kill_session();
            $args['user'] = $_SERVER['HTTP_X_REMOTE_USER'];
            $args['pass'] = $_SERVER['HTTP_X_REMOTE_USER_TOKEN'];
            $args['valid'] = true;
            $args['cookiecheck'] = false;
        }

        return $args;
    }

    public function login_after($args)
    {
        if ($this->has_token()) {
            $_SESSION['keycloak'] = true;
            $this->leave();
        }

        return $args;
    }

    public function login_failed($args)
    {
        if ($this->has_token()) {
            $this->leave();
        }

        return $args;
    }

    public function loginform_content($form)
    {
        $label = rcmail::get_instance()->gettext(['name' => 'oauthlogin', 'vars' => ['provider' => 'Keycloak']]);
        $form['buttons']['keycloak'] = [
            'outterclass' => 'oauthlogin',
            // The skin knows this id as its button for a second way to sign in.
            'content' => html::a(['href' => '/sso/webmail', 'id' => 'rcmloginoauth', 'class' => 'button oauth'], $label),
        ];

        return $form;
    }

    private function has_token()
    {
        return !empty($_SERVER['HTTP_X_REMOTE_USER']) && !empty($_SERVER['HTTP_X_REMOTE_USER_TOKEN']);
    }

    // Roundcube's own redirects are relative and would stay below /sso/.
    private function leave()
    {
        header('Location: /');
        exit;
    }
}
