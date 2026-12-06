const loginForm = document.getElementById('login-form');
const registerForm = document.getElementById('register-form');
const showLogin = document.getElementById('show-login');
const showRegister = document.getElementById('show-register');
const demoButton = document.getElementById('demo-button');
const demoVincentButton = document.getElementById('demo-vincent-button');

function showForm(registering) {
  loginForm.classList.toggle('hidden', registering);
  registerForm.classList.toggle('hidden', !registering);
  showLogin.classList.toggle('active', !registering);
  showRegister.classList.toggle('active', registering);
}

showLogin.addEventListener('click', () => showForm(false));
showRegister.addEventListener('click', () => showForm(true));

// Sends the form to the backend. On success the main page loads.
async function submit(url, data, errorBox) {
  errorBox.textContent = '';

  const res = await fetch(url, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data)
  });

  let body = {};

  try {
    body = await res.json();
  } catch {
    // No JSON in the response
  }

  if (res.ok) {
    window.location.href = '/';
  } else {
    errorBox.textContent = body.error || 'Something went wrong. Try again.';
  }
}

loginForm.addEventListener('submit', (e) => {
  e.preventDefault();

  submit('/api/login', {
    email: loginForm.elements.email.value,
    password: loginForm.elements.password.value
  }, loginForm.querySelector('.error'));
});

registerForm.addEventListener('submit', (e) => {
  e.preventDefault();

  const form = registerForm.elements;
  const errorBox = registerForm.querySelector('.error');

  if (form.password.value !== form.repeat.value) {
    errorBox.textContent = 'The passwords do not match.';
    return;
  }

  submit('/api/register', {
    firstName: form.firstName.value,
    lastName: form.lastName.value,
    email: form.email.value,
    phoneNumber: form.phoneNumber.value,
    password: form.password.value
  }, errorBox);
});

demoButton.addEventListener('click', () => {
  submit('/api/login/demo', {}, loginForm.querySelector('.error'));
  showForm(false);
});

demoVincentButton.addEventListener('click', () => {
  submit('/api/login/demo', { user: 'vincent' }, loginForm.querySelector('.error'));
  showForm(false);
});
