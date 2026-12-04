import React from 'react';
import mockbirdMarkUrl from '../assets/mockbird-mark.svg';

interface MockbirdMarkProps {
  className?: string;
}

export const MockbirdMark: React.FC<MockbirdMarkProps> = ({
  className = 'w-6 h-6 rounded-md shrink-0',
}) => (
  <img
    src={mockbirdMarkUrl}
    alt="Mockbird"
    className={className}
    draggable={false}
  />
);
