from __future__ import annotations
import numpy as np

class Logistic:
    """Small deterministic L2 logistic model; no sklearn/scipy dependency."""
    def __init__(self, l2=0.02, epochs=1400, lr=0.035):
        self.l2, self.epochs, self.lr = float(l2), int(epochs), float(lr)
        self.mean = self.scale = self.w = None
        self.b = 0.0

    @staticmethod
    def sigmoid(z):
        z = np.clip(z, -35, 35)
        return 1.0/(1.0+np.exp(-z))

    def _transform(self, X):
        X = np.asarray(X, dtype=float)
        if X.ndim != 2 or not np.isfinite(X).all():
            raise ValueError("Feature matrix must be finite and two-dimensional")
        return np.clip((X-self.mean)/self.scale, -8, 8)

    def fit(self, X, y):
        X = np.asarray(X,dtype=float); y = np.asarray(y,dtype=float)
        if X.ndim != 2 or y.ndim != 1 or len(X) != len(y) or not np.isfinite(X).all():
            raise ValueError("Invalid training arrays")
        if not np.isin(y,[0,1]).all() or len(np.unique(y)) != 2:
            raise ValueError("Both binary classes are required")
        self.mean = X.mean(axis=0)
        self.scale = X.std(axis=0)
        self.scale[self.scale < 1e-10] = 1.0
        Z = self._transform(X)
        self.w = np.zeros(Z.shape[1]); self.b = 0.0
        # Full-batch gradient descent with conservative fixed step.
        for k in range(self.epochs):
            p = self.sigmoid(Z@self.w+self.b)
            grad_w = Z.T@(p-y)/len(y) + self.l2*self.w
            grad_b = float(np.mean(p-y))
            step = self.lr/(1.0 + k/900.0)
            self.w -= step*grad_w
            self.b -= step*grad_b
        return self

    def predict(self, X):
        if self.w is None:
            raise ValueError("Model not fitted")
        return self.sigmoid(self._transform(X)@self.w+self.b)

class Platt:
    """Chronological validation-only probability calibration."""
    def __init__(self):
        self.a, self.b = 1.0, 0.0

    def fit(self, p, y, epochs=1200):
        p=np.clip(np.asarray(p,float),1e-5,1-1e-5)
        y=np.asarray(y,float)
        x=np.log(p/(1-p))
        a,b=1.0,0.0
        for k in range(epochs):
            q=1/(1+np.exp(-np.clip(a*x+b,-30,30)))
            rate=0.025/(1+k/1000)
            a-=rate*(np.mean((q-y)*x)+0.001*(a-1))
            b-=rate*np.mean(q-y)
        self.a,self.b=float(a),float(b)
        return self

    def predict(self,p):
        p=np.clip(np.asarray(p,float),1e-5,1-1e-5)
        x=np.log(p/(1-p))
        return 1/(1+np.exp(-np.clip(self.a*x+self.b,-30,30)))
