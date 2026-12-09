# -*- coding:utf-8 -*-
###################################################################
###   @FilePath: \Revowave_Visualization\data_generator\SpatialClustering.py
###   @Author: AceSix
###   @Date: 2026-03-11 20:14:51
###   @LastEditors: AceSix
###   @LastEditTime: 2026-03-11 21:35:32
###   @Copyright (C) 2026 Brown U. All rights reserved.
###################################################################
import os
os.environ["OMP_NUM_THREADS"] = '1'
from sklearn.cluster import KMeans
import numpy as np
from glob import glob
from dataclasses import dataclass
from tqdm.notebook import tqdm

from scipy.sparse import coo_matrix, csr_matrix
from scipy.sparse.csgraph import minimum_spanning_tree, connected_components
import scipy.sparse as sp


# -----------------------------
# Utilities
# -----------------------------
def _logsumexp(a, axis=-1, keepdims=False):
    a_max = np.max(a, axis=axis, keepdims=True) ### minus a_max increase stability
    out = a_max + np.log(np.sum(np.exp(a - a_max), axis=axis, keepdims=True) + 1e-300)
    return out if keepdims else np.squeeze(out, axis=axis)


def _diag_gaussian_logpdf(X, mu, var):
    D = X.shape[1]
    var = np.maximum(var, 1e-12)
    diff = X - mu
    return -0.5 * (
        D * np.log(2.0 * np.pi)
        + np.sum(np.log(var))
        + np.sum(diff * diff / var, axis=1)
    )

def _full_gaussian_logpdf(X, mu, Sigma):
    D = X.shape[1]
    Sigma = 0.5 * (Sigma + Sigma.T)
    Sigma = Sigma + 1e-12 * np.eye(D)

    sign, logdet = np.linalg.slogdet(Sigma)
    if sign <= 0:
        Sigma = Sigma + 1e-6 * np.eye(D)
        sign, logdet = np.linalg.slogdet(Sigma)

    diff = X - mu
    sol = np.linalg.solve(Sigma, diff.T).T
    quad = np.sum(diff * sol, axis=1)

    return -0.5 * (D * np.log(2.0 * np.pi) + logdet + quad)


# -----------------------------
# Spatial-Feature GMM (EM)
# Model:
#   p(s,x) = Σ_k N(s | μ^s_k, Σ^s_k) N(x | μ^x_k, diag(σ^2_k))
# - Spatial covariance: full 2x2 per component (regularized)
# - Feature covariance: diagonal per component (regularized)
# - Chunked E-step for big N
# -----------------------------
class SpatialGaussianMixtureModel:
    def __init__(
        self,
        n_components: int,
        max_iter: int = 50,
        tol: float = 1e-4,
        reg_covar_s: float = 1e-6,
        reg_covar_x: float = 1e-6,
        chunk_size: int = 200_000,
        standardize: bool = True,
        spatial_scale: float = 1.0,
        feature_scale: float = 1.0,
        random_state: int = 0,
        verbose: int = 1,
    ):
        self.K = int(n_components)
        self.max_iter = int(max_iter)
        self.tol = float(tol)
        self.reg_covar_s = float(reg_covar_s)
        self.reg_covar_x = float(reg_covar_x)
        self.chunk_size = int(chunk_size)
        self.standardize = bool(standardize)
        self.spatial_scale = spatial_scale
        self.feature_scale = feature_scale
        self.random_state = int(random_state)
        self.rng = np.random.default_rng(random_state)
        self.verbose = int(verbose)

        self.mu_s_ = None
        self.Sigma_s_ = None
        self.mu_x_ = None
        self.var_x_ = None

        self.S_mean_ = None
        self.S_std_ = None
        self.X_mean_ = None
        self.X_std_ = None

    def _transform(self, S, X):
        S = np.asarray(S, dtype=np.float64)
        X = np.asarray(X, dtype=np.float64)

        if self.standardize:
            if self.S_mean_ is None:
                self.S_mean_ = S.mean(axis=0)
                self.S_std_ = S.std(axis=0) + 1e-12
                self.X_mean_ = X.mean(axis=0)
                self.X_std_ = X.std(axis=0) + 1e-12
            S = (S - self.S_mean_) / self.S_std_
            X = (X - self.X_mean_) / self.X_std_
        return S, X

    def _inverse_transform_mu_x(self, mu_x):
        out = mu_x.copy()
        if self.feature_scale is not None:
            out = out * float(self.feature_scale)
        if self.standardize:
            out = out * self.X_std_ + self.X_mean_
        return out

    def _init_params(self, S, X):
        N, Ds = S.shape
        _, Dx = X.shape
    
        if Ds != 2:
            raise ValueError(f"Expected S to have shape (N, 2), got (N, {Ds})")
    
        seed_idx = np.empty(self.K, dtype=np.int64)
        seed_idx[0] = self.rng.integers(N)
    
        min_d2 = np.sum((S - S[seed_idx[0]]) ** 2, axis=1)
    
        for k in range(1, self.K):
            seed_idx[k] = np.argmax(min_d2)
            d2_new = np.sum((S - S[seed_idx[k]]) ** 2, axis=1)
            min_d2 = np.minimum(min_d2, d2_new)
    
        mu_s = S[seed_idx].copy()
        dist2 = np.sum((S[:, None, :] - mu_s[None, :, :]) ** 2, axis=2)
        labels = np.argmin(dist2, axis=1)
    
        self.mu_s_ = np.zeros((self.K, 2), dtype=np.float64)
        self.mu_x_ = np.zeros((self.K, Dx), dtype=np.float64)
        self.Sigma_s_ = np.zeros((self.K, 2, 2), dtype=np.float64)
        self.var_x_ = np.zeros((self.K, Dx), dtype=np.float64)
    
        global_cov_s = np.cov(S.T) + self.reg_covar_s * np.eye(2)
        global_var_x = X.var(axis=0) + self.reg_covar_x
    
        for k in range(self.K):
            idx = np.where(labels == k)[0]
    
            if len(idx) == 0:
                j = seed_idx[k]
                self.mu_s_[k] = S[j]
                self.mu_x_[k] = X[j]
                self.Sigma_s_[k] = global_cov_s.copy()
                self.var_x_[k] = global_var_x.copy()
                continue
    
            self.mu_s_[k] = S[idx].mean(axis=0)
            Sk = S[idx] - self.mu_s_[k]
            self.Sigma_s_[k] = (Sk.T @ Sk) / len(idx) + self.reg_covar_s * np.eye(2)
    
            self.mu_x_[k] = X[idx].mean(axis=0)
            self.var_x_[k] = X[idx].var(axis=0) + self.reg_covar_x
            
        
    def _e_step_chunk(self, S_chunk, X_chunk):
        n = S_chunk.shape[0]
        logp = np.empty((n, self.K), dtype=np.float64)
        for k in range(self.K):
            lp_s = _full_gaussian_logpdf(S_chunk, self.mu_s_[k], self.Sigma_s_[k])
            lp_x = _diag_gaussian_logpdf(X_chunk, self.mu_x_[k], self.var_x_[k])
            logp[:, k] = lp_s * self.spatial_scale + lp_x * self.feature_scale
    
        log_norm = _logsumexp(logp, axis=1, keepdims=True)
        log_resp = logp - log_norm
        ll_chunk = float(np.sum(log_norm))
        return log_resp, ll_chunk

    def fit(self, S, X):
        S, X = self._transform(S, X)
        N, Dx = S.shape[0], X.shape[1]

        self._init_params(S, X)

        prev_ll = -np.inf
        for it in range(1, self.max_iter + 1):
            Nk = np.zeros(self.K, dtype=np.float64)
            sum_s = np.zeros((self.K, 2), dtype=np.float64)
            sum_x = np.zeros((self.K, Dx), dtype=np.float64)
            sum_x2 = np.zeros((self.K, Dx), dtype=np.float64)
            sum_ssT = np.zeros((self.K, 2, 2), dtype=np.float64)

            ll = 0.0

            for start in range(0, N, self.chunk_size):
                end = min(N, start + self.chunk_size)
                Sc = S[start:end]
                Xc = X[start:end]

                log_resp, ll_chunk = self._e_step_chunk(Sc, Xc)
                resp = np.exp(log_resp)
                ll += ll_chunk

                Nk += resp.sum(axis=0)
                sum_s += resp.T @ Sc
                sum_x += resp.T @ Xc
                sum_x2 += resp.T @ (Xc * Xc)

                for k in range(self.K):
                    w = resp[:, k][:, None]
                    sum_ssT[k] += (w * Sc).T @ Sc

            Nk = np.maximum(Nk, 1e-12)
            self.mu_s_ = sum_s / Nk[:, None]
            self.mu_x_ = sum_x / Nk[:, None]

            for k in range(self.K):
                ExxT = sum_ssT[k] / Nk[k]
                mu = self.mu_s_[k][:, None]
                cov = ExxT - mu @ mu.T
                cov = 0.5 * (cov + cov.T)
                cov += self.reg_covar_s * np.eye(2)
                self.Sigma_s_[k] = cov

            Ex2 = sum_x2 / Nk[:, None]
            var = Ex2 - self.mu_x_ * self.mu_x_
            self.var_x_ = np.maximum(var, self.reg_covar_x)

            improve = ll - prev_ll
            if self.verbose:
                print(f"[EM] iter={it:03d}  ll={ll:.6e}  improve={improve:.3e}")

            if improve >= 0 and improve < self.tol * (abs(prev_ll) + 1.0):
                break

            prev_ll = ll

        return self

    def predict_proba(self, S, X):
        S, X = self._transform(S, X)
        N = S.shape[0]
        resp = np.empty((N, self.K), dtype=np.float64)

        for start in range(0, N, self.chunk_size):
            end = min(N, start + self.chunk_size)
            log_resp, _ = self._e_step_chunk(S[start:end], X[start:end])
            resp[start:end] = np.exp(log_resp)

        return resp

    def predict(self, S, X):
        return np.argmax(self.predict_proba(S, X), axis=1)

    def component_representatives(self, original_space: bool = True):
        if self.mu_x_ is None:
            raise RuntimeError("Call fit() first.")
        return self._inverse_transform_mu_x(self.mu_x_) if original_space else self.mu_x_.copy()

    def component_medoids(self, S, X, max_candidates_per_comp: int = 256, random_state: int = 0):
        rng = np.random.default_rng(random_state)
        resp = self.predict_proba(S, X)
        labels = resp.argmax(axis=1)
        reps = self.component_representatives(original_space=False)

        S_t, X_t = self._transform(S, X)
        idxs = np.full((self.K,), -1, dtype=np.int64)

        for k in range(self.K):
            members = np.where(labels == k)[0]
            if len(members) == 0:
                continue

            if len(members) > max_candidates_per_comp:
                cand = rng.choice(members, size=max_candidates_per_comp, replace=False)
            else:
                cand = members

            d2 = np.sum((X_t[cand] - reps[k]) ** 2, axis=1)
            idxs[k] = int(cand[np.argmin(d2)])

        return idxs
    

